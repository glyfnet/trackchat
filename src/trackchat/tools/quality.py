"""`check_quality` (spec §8.1, §9.8, FR-84): read-only."""

from __future__ import annotations

from pathlib import Path

from trackchat.core import quality
from trackchat.core.track import IndexedTrack
from trackchat.errors import ErrorCode, PluginError
from trackchat.models.quality import Copy, LowQualityTrack, QualityCheck
from trackchat.models.query import TrackQuery
from trackchat.runtime import Runtime
from trackchat.tools.health import _scope_echo, _scoped
from trackchat.tools.search import summary


def _exists(t: IndexedTrack) -> bool:
    return bool(t.path) and Path(t.path).is_file()


def check_quality(
    rt: Runtime,
    min_bitrate: int = 320,
    scope: TrackQuery | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> QualityCheck:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    if not 32 <= min_bitrate <= 2000:
        raise PluginError(ErrorCode.INVALID_INPUT, "min_bitrate is in kbps, 32 to 2000")
    if offset < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "offset must be 0 or more")
    tracks = _scoped(lib, idx, scope)
    found = quality.audit(tracks, idx.tracks, min_bitrate=min_bitrate, exists=_exists)
    # Fixable first, then the ones in most playlists.
    found.sort(key=lambda f: (not f.better_copies, -len(set(f.track.playlist_ids))))
    page = min(limit or state.config.page_size, state.config.page_size)
    return QualityCheck(
        checked_tracks=len(tracks),
        min_bitrate=min_bitrate,
        low_quality=len(found),
        with_better_copy=sum(1 for f in found if f.better_copies),
        in_playlists=sum(1 for f in found if f.track.playlist_ids),
        tracks=[
            LowQualityTrack(
                track=summary(f.track),
                format=f.track.format,
                bitrate=f.track.bitrate,
                playlist_count=len(set(f.track.playlist_ids)),
                better_copies=[
                    Copy(id=c.id, format=c.format, bitrate=c.bitrate, path=c.path)
                    for c in f.better_copies
                ],
            )
            for f in found[offset : offset + page]
        ],
        offset=offset,
        limit=page,
        scope_echo=_scope_echo(scope),
    )
