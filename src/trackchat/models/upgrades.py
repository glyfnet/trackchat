"""Results of the store shopping tools (spec §8.6, FR-99 to FR-101, D-34)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from trackchat.core.track import Format
from trackchat.core.upgrades import ArtistSort, DownloadStatus, Target
from trackchat.models.steps import STEPS_DOC
from trackchat.models.track import TrackSummary


class UpgradeCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track: TrackSummary
    format: Format
    bitrate: int | None
    playlist_count: int
    #: Paste into the store's search box.
    search: str
    #: A better copy already in the library: no need to buy it again.
    better_copy_id: str | None


class UpgradeList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: Target
    checked_tracks: int
    total: int  # tracks below the target
    in_playlists: int
    with_better_copy: int
    tracks: list[UpgradeCandidate]  # most played, most playlisted, best rated first
    offset: int
    limit: int
    scope_echo: dict[str, Any]


class ArtistInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    tracks: int
    plays: int
    rated: int  # tracks rated 4 or 5 stars
    newest_year: int | None  # the newest release year among their tracks
    #: Up to five of their titles you own, so a store search can skip them.
    owned: list[str]
    #: Paste into the store's search box (the artist's name).
    search: str


class ArtistList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sort: ArtistSort
    checked_tracks: int
    total: int
    artists: list[ArtistInfo]
    offset: int
    limit: int
    scope_echo: dict[str, Any]


class DownloadedFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    artist: str
    title: str
    format: Format
    bitrate: int | None
    length_s: int
    status: DownloadStatus
    #: upgrade / same_or_worse: the library track it would replace or matches.
    track: TrackSummary | None = None
    track_format: Format | None = None
    track_bitrate: int | None = None
    #: other_version: the library's versions of the song (another mix or edit).
    versions: list[TrackSummary] = []


class UpgradePair(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_id: str
    path: str


class DownloadMatches(BaseModel):
    model_config = ConfigDict(extra="forbid")

    files: int
    totals: dict[str, int]  # status -> count
    matches: list[DownloadedFile]  # one page: upgrades, then new, then the rest
    offset: int
    limit: int
    #: Every upgrade (all pages), ready for plan_upgrade_files.
    upgrade_pairs: list[UpgradePair]
    #: Every new or new_known_artist file (all pages), ready for plan_import.
    import_paths: list[str]
    steps: list[str] = Field(default_factory=list, description=STEPS_DOC)
