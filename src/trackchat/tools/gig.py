"""`check_gig_ready` (spec §8.1, §9.5, FR-80): read-only."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from trackchat.core import gig
from trackchat.core.playlists import resolve_playlist
from trackchat.core.track import IndexedTrack
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import reads
from trackchat.models.gig import GigIssue, GigReadiness
from trackchat.runtime import Runtime
from trackchat.tools.search import _members, summary


def _exists(t: IndexedTrack) -> bool:
    return bool(t.path) and Path(t.path).is_file()


def check_gig_ready(
    rt: Runtime,
    playlist: str,
    older_players: bool = False,
    min_bitrate: int = 320,
    offset: int = 0,
    limit: int | None = None,
) -> GigReadiness:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    if offset < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "offset must be 0 or more")
    if not 32 <= min_bitrate <= 2000:
        raise PluginError(ErrorCode.INVALID_INPUT, "min_bitrate is in kbps, 32 to 2000")
    pl = resolve_playlist(playlist, idx.playlists, idx.paths)
    if pl.kind == "folder":
        raise PluginError(ErrorCode.INVALID_INPUT, f"{idx.paths[pl.id]!r} is a folder")
    if pl.kind == "playlist":
        ids = list(idx.playlist_tracks.get(pl.id, []))
    else:
        ids = sorted(_members(lib, idx, [pl.id]))
    tracks = [idx.by_id[t] for t in ids]
    opts = gig.Options(older_players=older_players, min_bitrate=min_bitrate)
    cues = reads.cue_counts(lib.db(), list(dict.fromkeys(ids)))
    findings = gig.check_set(tracks, exists=_exists, cues=cues, opts=opts)
    counts = Counter(p for f in findings for p in f.problems)
    page = min(limit or state.config.page_size, state.config.page_size)
    bpms = [t.bpm for t in tracks if t.bpm]
    return GigReadiness(
        playlist=idx.paths[pl.id],
        track_count=len(tracks),
        total_length_s=sum(t.length_s for t in tracks),
        bpm_range=(min(bpms), max(bpms)) if bpms else None,
        ready=not any(f.blocking for f in findings),
        totals={p: counts[p] for p in gig.PROBLEM_ORDER if counts[p]},
        issues=[
            GigIssue(
                position=f.position,
                track=summary(f.track),
                format=f.track.format,
                bitrate=f.track.bitrate,
                sample_rate=f.track.sample_rate,
                problems=list(f.problems),
                blocking=f.blocking,
            )
            for f in findings[offset : offset + page]
        ],
        offset=offset,
        limit=page,
        options={"older_players": older_players, "min_bitrate": min_bitrate},
    )
