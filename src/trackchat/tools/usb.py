"""`check_usb_ready` (spec §8.1, §9.11, FR-88, D-29): read-only."""

from __future__ import annotations

from pathlib import Path

from trackchat.core import gig, usb
from trackchat.core.playlists import descendants, resolve_playlist
from trackchat.core.track import IndexedTrack
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import reads
from trackchat.models.usb import UsbIssue, UsbPlaylist, UsbReadiness
from trackchat.runtime import Runtime
from trackchat.tools.search import summary

MAX_PLAYLISTS = 200


def _file_size(t: IndexedTrack) -> int | None:
    if not t.path:
        return None
    p = Path(t.path)
    try:
        return p.stat().st_size if p.is_file() else None
    except OSError:
        return None


def check_usb_ready(
    rt: Runtime,
    playlist: str,
    usb_capacity_gb: float | None = None,
    older_players: bool = False,
    min_bitrate: int = 320,
    offset: int = 0,
    limit: int | None = None,
) -> UsbReadiness:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    if offset < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "offset must be 0 or more")
    if not 32 <= min_bitrate <= 2000:
        raise PluginError(ErrorCode.INVALID_INPUT, "min_bitrate is in kbps, 32 to 2000")
    if usb_capacity_gb is not None and not 0.1 <= usb_capacity_gb <= 100_000:
        raise PluginError(ErrorCode.INVALID_INPUT, "usb_capacity_gb is 0.1 to 100000")
    root = resolve_playlist(playlist, idx.playlists, idx.paths)
    pids = (
        [p for p in descendants(root.id, idx.children) if idx.playlists[p].kind != "folder"]
        if root.kind == "folder"
        else [root.id]
    )
    if not pids:
        raise PluginError(ErrorCode.INVALID_INPUT, f"{idx.paths[root.id]!r} has no playlists in it")

    sets: list[tuple[str, list[IndexedTrack]]] = []
    for pid in pids:
        info = idx.playlists[pid]
        if info.kind == "playlist":
            ids = list(idx.playlist_tracks.get(pid, []))
        else:
            ids = sorted(m for m in reads.smart_members(lib.db(), pid, info.name) if m in idx.by_id)
        sets.append((idx.paths[pid], [idx.by_id[t] for t in ids]))

    all_ids = list(dict.fromkeys(t.id for _, members in sets for t in members))
    report = usb.check_stick(
        sets,
        file_size=_file_size,
        cues=reads.cue_counts(lib.db(), all_ids),
        opts=gig.Options(older_players=older_players, min_bitrate=min_bitrate),
        capacity_bytes=None if usb_capacity_gb is None else int(usb_capacity_gb * 1e9),
    )
    page = min(limit or state.config.page_size, state.config.page_size)
    return UsbReadiness(
        root=idx.paths[root.id],
        playlist_count=len(report.playlists),
        playlists=[
            UsbPlaylist(path=p.path, track_count=p.track_count, ready=p.ready, totals=p.totals)
            for p in report.playlists[:MAX_PLAYLISTS]
        ],
        track_count=report.track_count,
        total_bytes=report.total_bytes,
        total_length_s=report.total_length_s,
        capacity_bytes=report.capacity_bytes,
        fits=report.fits,
        ready=report.ready,
        totals=report.totals,
        issues=[
            UsbIssue(
                track=summary(f.track),
                format=f.track.format,
                bitrate=f.track.bitrate,
                sample_rate=f.track.sample_rate,
                file_bytes=f.file_bytes,
                problems=list(f.problems),
                blocking=f.blocking,
                playlists=list(f.playlists),
            )
            for f in report.findings[offset : offset + page]
        ],
        offset=offset,
        limit=page,
        options={
            "older_players": older_players,
            "min_bitrate": min_bitrate,
            "usb_capacity_gb": usb_capacity_gb,
        },
    )
