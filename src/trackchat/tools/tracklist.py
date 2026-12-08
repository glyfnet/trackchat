"""`match_tracklist` (spec §8.1, §9.6, FR-82): read-only and offline."""

from __future__ import annotations

from trackchat.core.tracklist import Matcher, parse
from trackchat.errors import ErrorCode, PluginError
from trackchat.models.tracklist import TracklistLine, TracklistMatch, TrackMatch
from trackchat.runtime import Runtime
from trackchat.tools.search import summary

MAX_LINES = 500


def match_tracklist(
    rt: Runtime, tracklist: str, offset: int = 0, limit: int | None = None
) -> TracklistMatch:
    state = rt.load_config()
    idx = rt.library(state).index()
    if offset < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "offset must be 0 or more")
    lines = parse(tracklist)
    if not lines:
        raise PluginError(ErrorCode.INVALID_INPUT, "the tracklist is empty")
    if len(lines) > MAX_LINES:
        raise PluginError(
            ErrorCode.INVALID_INPUT, f"{len(lines)} lines; match at most {MAX_LINES} at a time"
        )
    matcher = Matcher(idx.tracks)
    results = [matcher.match(p) for p in lines]
    page = min(limit or state.config.page_size, state.config.page_size)
    return TracklistMatch(
        total_lines=len(results),
        counts={s: sum(r.status == s for r in results) for s in ("owned", "maybe", "missing")},
        owned_track_ids=[r.matches[0].track.id for r in results if r.status == "owned"],
        missing_lines=[r.line.raw for r in results if r.status == "missing"],
        lines=[
            TracklistLine(
                line_no=r.line.line_no,
                input=r.line.raw,
                artist=r.line.artist,
                title=r.line.title,
                status=r.status,
                matches=[TrackMatch(track=summary(m.track), score=m.score) for m in r.matches],
            )
            for r in results[offset : offset + page]
        ],
        offset=offset,
        limit=page,
    )
