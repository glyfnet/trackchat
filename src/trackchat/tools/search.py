"""`search_tracks` and `get_track` (spec §8.1, FR-10, FR-12, FR-13, NFR-04)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from trackchat.core import filter as core_filter
from trackchat.core.playlists import descendants, resolve_playlist
from trackchat.core.track import IndexedTrack, normalise
from trackchat.errors import ErrorCode, PluginError
from trackchat.library.index import LibraryIndex
from trackchat.library.reads import history_sessions, played_since, smart_members, track_extras
from trackchat.library.session import Library
from trackchat.models.query import TrackQuery
from trackchat.models.track import TrackDetail, TrackPage, TrackSummary
from trackchat.runtime import Runtime


def summary(t: IndexedTrack) -> TrackSummary:
    return TrackSummary(
        id=t.id,
        artist=t.artist,
        title=t.title,
        bpm=t.bpm,
        key=t.key.camelot if t.key else None,
        key_classic=t.key.classic if t.key else None,
        genre=t.genre,
        rating=t.rating,
        colour=t.colour,
        length_s=t.length_s,
        added=t.added,
        play_count=t.play_count,
    )


def _members(lib: Library, idx: LibraryIndex, refs: list[str]) -> frozenset[str]:
    out: set[str] = set()
    for ref in refs:
        pl = resolve_playlist(ref, idx.playlists, idx.paths)
        targets = [pl.id] + (descendants(pl.id, idx.children) if pl.kind == "folder" else [])
        for pid in targets:
            info = idx.playlists[pid]
            if info.kind == "playlist":
                out.update(idx.playlist_tracks.get(pid, []))
            elif info.kind == "smart":
                out.update(m for m in smart_members(lib.db(), pid, info.name) if m in idx.by_id)
    return frozenset(out)


def _check_tags(idx: LibraryIndex, q: TrackQuery) -> None:
    known = {normalise(n) for n in idx.my_tag_names}
    for name in [*q.my_tags_all, *q.my_tags_any, *q.my_tags_none]:
        if normalise(name) not in known:
            names = ", ".join(sorted(idx.my_tag_names)[:30])
            raise PluginError(
                ErrorCode.INVALID_INPUT, f"unknown My Tag {name!r}. Known tags: {names}"
            )


def resolve(lib: Library, idx: LibraryIndex, q: TrackQuery) -> core_filter.Resolved:
    """The library lookups a query needs: playlist members and play history."""
    members = _members(lib, idx, q.in_playlists) if q.in_playlists else None
    played = not_played = None
    if q.played_since is not None or q.not_played_since is not None:
        sessions = history_sessions(lib.db())
        if q.played_since is not None:
            played = played_since(lib.db(), sessions, q.played_since)
        if q.not_played_since is not None:
            not_played = played_since(lib.db(), sessions, q.not_played_since)
    scores = idx.text_index().search(q.fuzzy_text) if q.fuzzy_text is not None else None
    return core_filter.Resolved(members, played, not_played, scores)


def _echo(q: TrackQuery, limit: int) -> dict[str, Any]:
    """The set filters as understood: keys in Camelot, the limit actually applied."""
    keys = [core_filter.resolve_key(k).camelot for k in q.keys]
    compat = (
        core_filter.resolve_key(q.compatible_with_key).camelot if q.compatible_with_key else None
    )
    understood = q.model_copy(update={"keys": keys, "compatible_with_key": compat})
    echo = understood.model_dump(mode="json", exclude_defaults=True)
    echo["limit"] = limit
    return echo


def search_tracks(rt: Runtime, q: TrackQuery) -> TrackPage:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    page_size = state.config.page_size
    limit = min(q.limit or page_size, page_size)
    echo = _echo(q, limit)  # validates keys before any work
    _check_tags(idx, q)
    resolved = resolve(lib, idx, q)
    matched = core_filter.search(idx.tracks, q, resolved)
    page = matched[q.offset : q.offset + limit]
    scores = resolved.text_scores
    return TrackPage(
        total=len(matched),
        offset=q.offset,
        tracks=[summary(t) for t in page],
        query_echo=echo,
        scores=[scores[t.id] for t in page] if scores is not None else [],
    )


def get_track(rt: Runtime, track_id: str) -> TrackDetail:
    lib = rt.library(rt.load_config())
    idx = lib.index()
    t = idx.by_id.get(track_id)
    if t is None:
        raise PluginError(ErrorCode.NOT_FOUND, f"no track with ID {track_id!r}")
    extras = track_extras(lib.db(), track_id)
    return TrackDetail(
        **summary(t).model_dump(),
        album=t.album,
        label=t.label,
        composer=t.composer,
        remixer=t.remixer,
        original_artist=t.original_artist,
        comment=t.comment,
        isrc=t.isrc,
        release_year=t.release_year,
        track_no=t.track_no,
        disc_no=t.disc_no,
        format=t.format,
        bitrate=t.bitrate,
        sample_rate=t.sample_rate,
        path=t.path,
        file_exists=bool(t.path) and Path(t.path).is_file(),
        file_created=t.file_created,
        analysed=t.analysed,
        my_tags=list(t.my_tags),
        playlists=sorted(idx.paths[p] for p in t.playlist_ids if p in idx.paths),
        hot_cue_count=extras.hot_cue_count,
        memory_cue_count=extras.memory_cue_count,
        last_played=extras.last_played,
        history_count=extras.history_count,
    )


def resolve_track_ids(
    rt: Runtime, track_ids: list[str] | None, query: TrackQuery | None
) -> list[str]:
    """The tracks a plan targets: explicit IDs, or every match of a query (D-07, spec §8.2).

    A query's sort is kept but its limit and offset are ignored, so the plan lists
    exactly the tracks it will change.
    """
    if (track_ids is None) == (query is None):
        raise PluginError(ErrorCode.INVALID_INPUT, "give either track_ids or query")
    lib = rt.library(rt.load_config())
    idx = lib.index()
    if track_ids is not None:
        ids = list(dict.fromkeys(track_ids))
        unknown = [t for t in ids if t not in idx.by_id]
        if unknown:
            raise PluginError(ErrorCode.NOT_FOUND, "no tracks with IDs: " + ", ".join(unknown[:10]))
    else:
        assert query is not None
        if query.fuzzy_text is not None:
            raise PluginError(
                ErrorCode.INVALID_INPUT,
                "fuzzy_text can't choose the tracks a plan changes, because close spellings "
                "match too. Search with it, check the results with the user, then pass "
                "track_ids",
            )
        _echo(query, 1)  # validates keys
        _check_tags(idx, query)
        ids = [t.id for t in core_filter.search(idx.tracks, query, resolve(lib, idx, query))]
    if not ids:
        raise PluginError(ErrorCode.INVALID_INPUT, "no tracks to change: the list is empty")
    return ids
