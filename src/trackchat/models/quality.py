"""check_quality result (spec §8.1, FR-84)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from trackchat.core.track import Format
from trackchat.models.track import TrackSummary


class Copy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    format: Format
    bitrate: int | None
    path: str


class LowQualityTrack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track: TrackSummary
    format: Format
    bitrate: int | None
    playlist_count: int
    #: Copies with the same artist and title that are lossless or a higher
    #: bitrate and whose file exists, best first. Swap one in with a playlist
    #: replace_track action.
    better_copies: list[Copy]


class QualityCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checked_tracks: int
    min_bitrate: int
    low_quality: int  # every low-bitrate track in scope
    with_better_copy: int
    in_playlists: int  # low-bitrate tracks in at least one playlist
    tracks: list[LowQualityTrack]  # one page: tracks with a better copy first
    offset: int
    limit: int
    scope_echo: dict[str, Any]
