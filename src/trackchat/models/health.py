"""check_library and get_library_stats results (spec §8.1, FR-16, FR-40 to FR-42)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from trackchat.core.track import Format
from trackchat.models.steps import STEPS_DOC
from trackchat.models.track import TrackSummary


class Bucket(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str
    count: int


class LibraryStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    total_length_s: int
    never_played: int
    added_last_30_days: int
    by_genre: list[Bucket]  # most common first; at most `top`, the rest summed in "(other)"
    by_key: list[Bucket]  # Camelot order
    by_bpm: list[Bucket]  # 5-BPM buckets, ascending
    by_format: list[Bucket]
    by_rating: list[Bucket]  # 0-5 stars
    scope_echo: dict[str, Any]


class MissingFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track: TrackSummary
    path: str  # empty when the track has no path at all


class DuplicateCopy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    artist: str
    title: str
    format: Format
    bitrate: int | None
    length_s: int
    play_count: int
    playlist_count: int
    my_tag_count: int
    added: str | None
    path: str


class DuplicateGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str  # normalised "artist - title", or the shared path
    reason: str  # same_file, same_name or same_audio (same length and file size)
    copies: list[DuplicateCopy]


class DuplicateCue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cue_id: str
    label: str  # "hot cue B" or "memory cue"
    position: str  # m:ss.mmm
    comment: str
    same_as: str  # the cue kept, such as "hot cue A"


class DuplicateCueTrack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track: TrackSummary
    remove: list[DuplicateCue]


class UntaggedTrack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track: TrackSummary
    #: Any of no_artist, no_genre, no_bpm, no_key (fix with plan_track_edit or
    #: analysis), not_analysed (fix by analysing in Rekordbox).
    missing: list[str]


class LibraryCheck(BaseModel):
    """Findings per check; offset and limit apply to each list separately."""

    model_config = ConfigDict(extra="forbid")

    checked_tracks: int
    totals: dict[str, int]  # check -> number of findings (groups for duplicates)
    offset: int
    limit: int
    missing_files: list[MissingFile] = []
    duplicates: list[DuplicateGroup] = []
    untagged: list[UntaggedTrack] = []
    untagged_by_reason: dict[str, int] = {}
    duplicate_cues: list[DuplicateCueTrack] = []
    duplicate_cue_count: int = 0  # cues to remove, across every track
    steps: list[str] = Field(default_factory=list, description=STEPS_DOC)
