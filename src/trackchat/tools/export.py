"""`export_playlist` (spec §8.1, §9.7, FR-83): read-only; returns text."""

from __future__ import annotations

from pathlib import Path

from trackchat.core import export
from trackchat.core.export import ExportFormat
from trackchat.core.playlists import resolve_playlist
from trackchat.errors import ErrorCode, PluginError
from trackchat.models.export import PlaylistExport
from trackchat.runtime import Runtime
from trackchat.tools.search import _members

MAX_EXPORT = 2000


def export_playlist(
    rt: Runtime, playlist: str, format: ExportFormat = "setlist", with_paths: bool = True
) -> PlaylistExport:
    lib = rt.library(rt.load_config())
    idx = lib.index()
    pl = resolve_playlist(playlist, idx.playlists, idx.paths)
    if pl.kind == "folder":
        raise PluginError(ErrorCode.INVALID_INPUT, f"{idx.paths[pl.id]!r} is a folder")
    if pl.kind == "playlist":
        ids = list(idx.playlist_tracks.get(pl.id, []))
    else:
        members = _members(lib, idx, [pl.id])
        ids = [
            t.id
            for t in sorted(idx.tracks, key=lambda t: (t.artist.casefold(), t.title.casefold()))
            if t.id in members
        ]
    if len(ids) > MAX_EXPORT:
        raise PluginError(
            ErrorCode.INVALID_INPUT, f"{len(ids)} tracks; export at most {MAX_EXPORT} at a time"
        )
    tracks = [idx.by_id[t] for t in ids]
    if format == "m3u8":
        content = export.m3u8(tracks)
    elif format == "csv":
        content = export.to_csv(tracks, with_paths)
    else:
        content = export.setlist(idx.paths[pl.id], tracks)
    return PlaylistExport(
        playlist=idx.paths[pl.id],
        format=format,
        track_count=len(tracks),
        total_length_s=sum(t.length_s for t in tracks),
        missing_files=sum(1 for t in tracks if not t.path or not Path(t.path).is_file()),
        suggested_filename=export.filename(pl.name, format),
        content=content,
    )
