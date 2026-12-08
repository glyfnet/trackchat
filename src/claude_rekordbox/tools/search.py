"""`search_tracks` and `get_track` (spec §8.1, FR-10, FR-12, FR-13, NFR-04)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from claude_rekordbox.core import filter as core_filter
from claude_rekordbox.core.playlists import descendants, resolve_playlist
from claude_rekordbox.core.track import IndexedTrack, normalise
from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library.index import LibraryIndex
from claude_rekordbox.library.reads import smart_members, track_extras
from claude_rekordbox.library.session import Library
from claude_rekordbox.models.query import TrackQuery
from claude_rekordbox.models.track import TrackDetail, TrackPage, TrackSummary
from claude_rekordbox.runtime import Runtime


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
    members = _members(lib, idx, q.in_playlists) if q.in_playlists else None
    matched = core_filter.search(idx.tracks, q, core_filter.Resolved(members))
    return TrackPage(
        total=len(matched),
        offset=q.offset,
        tracks=[summary(t) for t in matched[q.offset : q.offset + limit]],
        query_echo=echo,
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
