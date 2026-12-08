"""check_gig_ready result (spec §8.1, FR-80)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from trackchat.core.track import Format
from trackchat.models.track import TrackSummary


class GigIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    position: int  # 1-based, in playlist order
    track: TrackSummary
    format: Format
    bitrate: int | None
    sample_rate: int | None
    problems: list[str]
    blocking: bool  # the track won't play on the night


class GigReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid")

    playlist: str  # full path
    track_count: int
    total_length_s: int
    bpm_range: tuple[float, float] | None
    #: No blocking problems. Warnings (low bitrate, no cues, ...) don't count.
    ready: bool
    #: Problem -> number of positions with it, every position counted.
    totals: dict[str, int]
    issues: list[GigIssue]  # one page, in playlist order
    offset: int
    limit: int
    options: dict[str, object]
