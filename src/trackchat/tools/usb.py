"""`check_usb_ready` and `compare_usb` (spec §8.1, §9.11, §9.12, FR-88, FR-89): read-only."""

from __future__ import annotations

import struct
from collections.abc import Callable
from pathlib import Path

from trackchat.core import gig, usb, usb_compare
from trackchat.core.playlists import descendants, resolve_playlist
from trackchat.core.track import IndexedTrack
from trackchat.device import pdb, stick
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import reads
from trackchat.library.index import LibraryIndex
from trackchat.library.session import Library
from trackchat.models.usb import (
    UsbComparison,
    UsbFieldDiff,
    UsbIssue,
    UsbPlaylist,
    UsbPlaylistDiff,
    UsbReadiness,
    UsbTrackDiff,
    UsbTrackRef,
)
from trackchat.progress import step
from trackchat.runtime import Runtime
from trackchat.tools.search import summary

MAX_PLAYLISTS = 200
#: Playlists named per track in compare_usb, to keep a page small (spec §8).
TRACK_PLAYLISTS = 3


def _file_size(t: IndexedTrack) -> int | None:
    if not t.path:
        return None
    p = Path(t.path)
    try:
        return p.stat().st_size if p.is_file() else None
    except OSError:
        return None


def _tracks(lib: Library, idx: LibraryIndex, pid: str) -> list[IndexedTrack]:
    info = idx.playlists[pid]
    if info.kind == "playlist":
        ids = list(idx.playlist_tracks.get(pid, []))
    else:
        ids = sorted(m for m in reads.smart_members(lib.db(), pid, info.name) if m in idx.by_id)
    return [idx.by_id[t] for t in ids]


def _playlists_under(idx: LibraryIndex, root_id: str) -> list[str]:
    root = idx.playlists[root_id]
    if root.kind != "folder":
        return [root_id]
    return [p for p in descendants(root_id, idx.children) if idx.playlists[p].kind != "folder"]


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
    pids = _playlists_under(idx, root.id)
    if not pids:
        raise PluginError(ErrorCode.INVALID_INPUT, f"{idx.paths[root.id]!r} has no playlists in it")

    sets = [(idx.paths[pid], _tracks(lib, idx, pid)) for pid in pids]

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


def _file_on_stick(root: Path) -> Callable[[str], bool]:
    def check(rel: str) -> bool:
        try:
            return (root / rel.lstrip("/")).is_file()
        except OSError:
            return False

    return check


def find_stick(name: str | None) -> Path:
    """The stick to compare: a path, a volume name, or the only stick plugged in."""
    if name:
        given = Path(name).expanduser()
        if given.is_absolute():
            if not stick.is_stick(given):
                raise PluginError(
                    ErrorCode.NOT_FOUND, f"{name!r} has no PIONEER/rekordbox/export.pdb"
                )
            return given
    found = stick.find_sticks()
    if name:
        hits = [p for p in found if p.name.casefold() == name.casefold()]
        if len(hits) == 1:
            return hits[0]
    if not name and len(found) == 1:
        return found[0]
    names = ", ".join(p.name for p in found) or "none"
    if not found:
        raise PluginError(
            ErrorCode.NOT_FOUND,
            "No Pioneer USB stick found. Plug in a stick Rekordbox has exported to "
            "(it has a PIONEER folder).",
        )
    raise PluginError(
        ErrorCode.INVALID_INPUT, f"Say which stick to compare. Sticks plugged in: {names}"
    )


def compare_usb(
    rt: Runtime,
    stick_name: str | None = None,
    playlist: str | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> UsbComparison:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    if offset < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "offset must be 0 or more")
    root_path = find_stick(stick_name)
    step(f"Reading the stick's export.pdb at {root_path}")
    try:
        export = pdb.read_export(root_path / stick.EXPORT)
    except (OSError, pdb.PdbError, struct.error) as e:
        raise PluginError(
            ErrorCode.INVALID_INPUT, f"Couldn't read the stick's export.pdb: {e}"
        ) from e

    root: str | None = None
    if playlist:
        r = resolve_playlist(playlist, idx.playlists, idx.paths)
        root = idx.paths[r.id]
        pids = _playlists_under(idx, r.id)
        if not pids:
            raise PluginError(ErrorCode.INVALID_INPUT, f"{root!r} has no playlists in it")
    else:
        stick_paths = {
            usb_compare.fold(p)
            for pid, p in export.playlist_paths().items()
            if not export.playlists[pid].is_folder
        }
        pids = [
            pid
            for pid, info in idx.playlists.items()
            if info.kind != "folder" and usb_compare.fold(idx.paths[pid]) in stick_paths
        ]
    step(
        f"The stick has {len(export.tracks)} tracks; comparing {len(pids)} playlists "
        "and checking each track's file on the stick"
    )
    lib_lists = [
        usb_compare.LibraryPlaylist(
            idx.paths[pid],
            "smart" if idx.playlists[pid].kind == "smart" else "playlist",
            _tracks(lib, idx, pid),
        )
        for pid in pids
    ]
    result = usb_compare.compare(
        lib_lists, export, root=root, file_on_stick=_file_on_stick(root_path)
    )
    page = min(limit or state.config.page_size, state.config.page_size)
    step("In sync" if result.in_sync else "Compared: some playlists or tracks differ")
    return UsbComparison(
        stick=str(root_path),
        has_onelibrary=stick.has_onelibrary(root_path),
        compared="export.pdb",
        root=root,
        stick_track_count=len(export.tracks),
        stick_playlist_count=sum(not p.is_folder for p in export.playlists.values()),
        in_sync=result.in_sync,
        totals=result.totals,
        playlists=[
            UsbPlaylistDiff(
                path=d.path,
                kind=d.kind,
                stick_path=d.stick_path,
                status=d.status,
                to_add=d.to_add,
                to_remove=d.to_remove,
                order_differs=d.order_differs,
            )
            for d in [d for d in result.playlists if d.status != "same"][:MAX_PLAYLISTS]
        ],
        only_on_stick=result.only_on_stick[:MAX_PLAYLISTS],
        tracks=[
            UsbTrackDiff(
                problem=d.problem,
                track=UsbTrackRef(id=d.track.id, artist=d.track.artist, title=d.track.title),
                stick_path=d.stick.file_path if d.stick and d.problem == "file_missing" else None,
                fields=[
                    UsbFieldDiff(field=f.field, library=f.library, stick=f.stick) for f in d.fields
                ],
                playlists=list(d.playlists[:TRACK_PLAYLISTS]),
                playlist_count=len(d.playlists),
            )
            for d in result.tracks[offset : offset + page]
            if d.track is not None
        ],
        offset=offset,
        limit=page,
    )
