"""check_usb_ready result (spec §8.1, FR-88)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from trackchat.core.track import Format
from trackchat.models.track import TrackSummary


class UsbPlaylist(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    track_count: int
    ready: bool  # nothing in this playlist blocks
    totals: dict[str, int]


class UsbIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track: TrackSummary
    format: Format
    bitrate: int | None
    sample_rate: int | None
    file_bytes: int | None  # None: the file isn't there
    problems: list[str]
    blocking: bool
    playlists: list[str]  # the checked playlists that hold the track


class UsbReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root: str  # the folder or playlist checked
    playlist_count: int
    playlists: list[UsbPlaylist]  # at most 200, in tree order
    track_count: int  # each track once
    total_bytes: int  # audio files that exist
    total_length_s: int
    capacity_bytes: int | None
    #: total_bytes fits in the capacity with 5% left for analysis files and artwork.
    fits: bool | None
    #: No blocking problems in any playlist. Warnings don't count.
    ready: bool
    #: Problem -> tracks with it; repeated and duplicate count playlist positions.
    totals: dict[str, int]
    issues: list[UsbIssue]  # one page: blocking first
    offset: int
    limit: int
    options: dict[str, object]
