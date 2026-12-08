"""match_tracklist result (spec §8.1, FR-82)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from trackchat.models.track import TrackSummary


class TrackMatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track: TrackSummary
    score: float  # 0 to 1


class TracklistLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_no: int  # 1-based, blank lines not counted
    input: str
    artist: str  # as parsed from the line; empty when the line has no artist
    title: str
    status: str  # owned, maybe or missing
    matches: list[TrackMatch]  # best first, at most 3; empty when missing


class TracklistMatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_lines: int
    counts: dict[str, int]  # owned, maybe, missing
    #: The best match of every owned line, in tracklist order, for a playlist.
    owned_track_ids: list[str]
    #: Every missing line as typed: the shopping list.
    missing_lines: list[str]
    lines: list[TracklistLine]  # one page
    offset: int
    limit: int
