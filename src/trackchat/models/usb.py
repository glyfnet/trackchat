"""check_usb_ready result (spec §8.1, FR-88)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from trackchat.core.track import Format
from trackchat.models.steps import STEPS_DOC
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


class UsbPlaylistDiff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str  # in the library
    kind: str  # playlist or smart
    stick_path: str | None  # the matching playlist on the stick
    status: str  # same, different or missing_on_stick
    to_add: int  # library tracks the stick's copy lacks
    to_remove: int  # tracks on the stick's copy no longer in the library's
    order_differs: bool


class UsbFieldDiff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    library: str
    stick: str


class UsbTrackRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str  # library track ID: get_track has the rest
    artist: str
    title: str


class UsbTrackDiff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    problem: str  # not_on_stick, file_missing or stale
    track: UsbTrackRef
    stick_path: str | None  # file_missing only: the path the stick's database lists
    fields: list[UsbFieldDiff]  # for stale: what differs
    playlists: list[str]  # up to 3 of the compared library playlists that hold it
    playlist_count: int  # how many compared playlists hold it


class UsbComparison(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stick: str  # where the stick is mounted
    #: The stick has OneLibrary (needed by CDJ-3000X, XDJ-AZ, OPUS-QUAD, OMNIS-DUO).
    has_onelibrary: bool
    compared: str  # the stick library read: export.pdb
    root: str | None  # the library folder or playlist compared; None: matched by path
    stick_track_count: int
    stick_playlist_count: int
    #: Nothing to sync: every playlist the same, no stale or missing tracks.
    in_sync: bool
    totals: dict[str, int]
    #: Only playlists a sync would change (totals["same"] counts the rest), at most 200.
    playlists: list[UsbPlaylistDiff]
    only_on_stick: list[str]  # stick playlists with no library match (at most 200)
    tracks: list[UsbTrackDiff]  # one page: not_on_stick, file_missing, then stale
    offset: int
    limit: int
    steps: list[str] = Field(default_factory=list, description=STEPS_DOC)
