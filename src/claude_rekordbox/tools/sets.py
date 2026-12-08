"""`find_compatible_tracks` and `order_tracks` (spec §8.1, §9, FR-15, FR-34)."""

from __future__ import annotations

from typing import Literal

from claude_rekordbox.core import filter as core_filter
from claude_rekordbox.core import ordering
from claude_rekordbox.core.keys import compatible, relation
from claude_rekordbox.core.playlists import resolve_playlist
from claude_rekordbox.core.track import IndexedTrack
from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.models.query import TrackQuery
from claude_rekordbox.models.track import (
    CompatiblePage,
    CompatibleTrack,
    OrderedSet,
    TransitionView,
)
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.tools.search import _check_tags, _echo, _members, summary

#: order_tracks returns every track, so it takes at most this many (NFR-04).
MAX_ORDER = 200


def _nearest_bpm(seed: float, bpm: float, half_double: bool) -> float:
    options = [bpm, bpm * 2, bpm / 2] if half_double else [bpm]
    return min(options, key=lambda b: abs(b - seed))


def find_compatible_tracks(
    rt: Runtime,
    track_id: str,
    bpm_tolerance_pct: float | None = None,
    include_half_double: bool = False,
    extra: TrackQuery | None = None,
) -> CompatiblePage:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    seed = idx.by_id.get(track_id)
    if seed is None:
        raise PluginError(ErrorCode.NOT_FOUND, f"no track with ID {track_id!r}")
    if not seed.bpm:
        raise PluginError(
            ErrorCode.INVALID_INPUT, "that track has no BPM; analyse it in Rekordbox first"
        )
    tol = state.config.bpm_tolerance_pct if bpm_tolerance_pct is None else bpm_tolerance_pct
    q = extra or TrackQuery()
    if q.compatible_with_key or q.bpm_min is not None or q.bpm_max is not None:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            "extra must not set compatible_with_key, bpm_min or bpm_max: the seed track sets them",
        )
    page_size = state.config.page_size
    limit = min(q.limit or page_size, page_size)
    _echo(q, limit)
    _check_tags(idx, q)
    members = _members(lib, idx, q.in_playlists) if q.in_playlists else None
    warnings: list[str] = []
    if seed.key is None:
        warnings.append("The seed track has no key, so only BPM was matched.")

    def fits(t: IndexedTrack) -> bool:
        if t.id == seed.id:
            return False
        if seed.key is not None and (t.key is None or t.key not in compatible(seed.key)):
            return False
        return ordering.bpm_compatible(seed.bpm, t.bpm, tol, include_half_double)

    pool = [t for t in core_filter.search(idx.tracks, q, core_filter.Resolved(members)) if fits(t)]
    assert seed.bpm is not None

    def closeness(t: IndexedTrack) -> tuple[int, float, str]:
        assert t.bpm is not None and seed.bpm is not None
        kd = 0 if seed.key is None or t.key is None else (relation(seed.key, t.key) != "same")
        pct = abs(_nearest_bpm(seed.bpm, t.bpm, include_half_double) - seed.bpm) / seed.bpm
        return (int(kd), pct, t.id)

    if not q.sort:
        pool.sort(key=closeness)
    out = []
    for t in pool[q.offset : q.offset + limit]:
        assert t.bpm is not None
        near = _nearest_bpm(seed.bpm, t.bpm, include_half_double)
        out.append(
            CompatibleTrack(
                **summary(t).model_dump(),
                key_relation="unknown"
                if seed.key is None or t.key is None
                else relation(seed.key, t.key),
                bpm_change_pct=round((near - seed.bpm) / seed.bpm * 100, 1),
            )
        )
    lo, hi = seed.bpm * (1 - tol / 100), seed.bpm * (1 + tol / 100)
    return CompatiblePage(
        seed=summary(seed),
        bpm_range=(round(lo, 2), round(hi, 2)),
        keys=sorted(k.camelot for k in compatible(seed.key)) if seed.key else [],
        total=len(pool),
        offset=q.offset,
        tracks=out,
        warnings=warnings,
    )


def order_tracks(
    rt: Runtime,
    track_ids: list[str] | None = None,
    playlist: str | None = None,
    mode: ordering.Mode = "harmonic",
    direction: Literal["up", "down", "peak"] = "up",
    peak_at: float = 0.7,
    start_track_id: str | None = None,
) -> OrderedSet:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    if (track_ids is None) == (playlist is None):
        raise PluginError(ErrorCode.INVALID_INPUT, "give either track_ids or playlist")
    if not 0 <= peak_at <= 1:
        raise PluginError(ErrorCode.INVALID_INPUT, "peak_at is a fraction from 0 to 1")
    if playlist is not None:
        pl = resolve_playlist(playlist, idx.playlists, idx.paths)
        if pl.kind == "folder":
            raise PluginError(ErrorCode.INVALID_INPUT, f"{idx.paths[pl.id]!r} is a folder")
        if pl.kind == "playlist":
            ids = list(dict.fromkeys(idx.playlist_tracks.get(pl.id, [])))
        else:
            ids = sorted(_members(lib, idx, [pl.id]))
    else:
        assert track_ids is not None
        ids = list(dict.fromkeys(track_ids))
        unknown = [t for t in ids if t not in idx.by_id]
        if unknown:
            raise PluginError(ErrorCode.NOT_FOUND, "no tracks with IDs: " + ", ".join(unknown[:10]))
    if not ids:
        raise PluginError(ErrorCode.INVALID_INPUT, "there are no tracks to order")
    if len(ids) > MAX_ORDER:
        raise PluginError(
            ErrorCode.INVALID_INPUT, f"{len(ids)} tracks; order_tracks takes at most {MAX_ORDER}"
        )
    start = None
    if start_track_id is not None:
        if start_track_id not in ids:
            raise PluginError(ErrorCode.INVALID_INPUT, "start_track_id is not one of the tracks")
        start = idx.by_id[start_track_id]
    tol = state.config.bpm_tolerance_pct
    tracks = [idx.by_id[t] for t in ids]
    ordered = ordering.order(
        tracks, mode, tol_pct=tol, direction=direction, peak_at=peak_at, start=start
    )
    steps = [
        TransitionView(
            from_id=s.from_id,
            to_id=s.to_id,
            key_relation=s.key_relation,
            bpm_change_pct=s.bpm_change_pct,
            clash=s.clash,
        )
        for s in ordering.transitions(ordered, tol)
    ]
    return OrderedSet(
        mode=mode if mode == "harmonic" else f"bpm_ramp ({direction})",
        ordered=[summary(t) for t in ordered],
        transitions=steps,
        clash_count=sum(s.clash for s in steps),
        total_length_s=sum(t.length_s for t in ordered),
    )
