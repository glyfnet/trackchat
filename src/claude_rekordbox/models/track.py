"""Track views returned by tools (spec §7.2, FR-12, FR-13)."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict

from claude_rekordbox.core.track import Format


class TrackSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    artist: str
    title: str
    bpm: float | None
    key: str | None  # Camelot, e.g. "8A"
    key_classic: str | None  # e.g. "Am"
    genre: str
    rating: int
    colour: str | None
    length_s: int
    added: date | None
    play_count: int


class TrackDetail(TrackSummary):
    album: str
    label: str
    composer: str
    remixer: str
    original_artist: str
    comment: str
    isrc: str
    release_year: int | None
    track_no: int | None
    disc_no: int | None
    format: Format
    bitrate: int | None
    sample_rate: int | None
    path: str
    file_exists: bool
    file_created: date | None
    analysed: bool
    my_tags: list[str]
    playlists: list[str]  # paths
    hot_cue_count: int
    memory_cue_count: int
    last_played: date | None
    history_count: int


class TrackPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    offset: int
    tracks: list[TrackSummary]
    #: The filters that were set, as the server understood them (keys in Camelot,
    #: the limit actually applied). Show this to the user (FR-11).
    query_echo: dict[str, Any]
