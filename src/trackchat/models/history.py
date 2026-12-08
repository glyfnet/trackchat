"""Play history results (spec §8.1, FR-81)."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict

from trackchat.models.track import TrackSummary


class HistorySession(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    date: date | None
    track_count: int  # live tracks still in the collection


class HistoryList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    offset: int
    sessions: list[HistorySession]  # newest first


class HistoryTracks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session: HistorySession
    total: int
    offset: int
    tracks: list[TrackSummary]  # in play order
