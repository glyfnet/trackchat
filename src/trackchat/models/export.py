"""export_playlist result (spec §8.1, FR-83)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class PlaylistExport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    playlist: str  # full path
    format: str  # m3u8, csv or setlist
    track_count: int
    total_length_s: int
    missing_files: int  # tracks whose file isn't on disk (still listed)
    suggested_filename: str
    #: The file's text. Nothing is written: save it where the user asks.
    content: str
