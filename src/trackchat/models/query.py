"""`TrackQuery` (spec §7.1, FR-10). Set fields are AND'd; values in one list are OR'd."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from trackchat.core.track import Format

SortKey = Literal["bpm", "key", "artist", "title", "added", "rating", "play_count", "length"]


class SortSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: SortKey
    order: Literal["asc", "desc"] = "asc"


class TrackQuery(BaseModel):
    """Search filters. Text matching ignores case and accents and matches substrings."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = Field(
        default=None, description="Every word must appear in title, artist, album or comment"
    )
    fuzzy_text: str | None = Field(
        default=None,
        description=(
            "Ranked, typo-tolerant search over title, artist, album, genre, label and "
            "comment: best match first unless sort is set, with scores in the result. "
            "Use when exact text finds nothing or the spelling is uncertain. Plan tools "
            "refuse it: search first, then pass track_ids"
        ),
    )
    title: list[str] = []
    artist: list[str] = []
    album: list[str] = []
    genre: list[str] = []
    label: list[str] = []
    comment: list[str] = []
    bpm_min: float | None = Field(default=None, ge=0)
    bpm_max: float | None = Field(default=None, ge=0)
    bpm_include_half_double: bool = Field(
        default=False, description="Also match half and double the BPM range"
    )
    keys: list[str] = Field(
        default=[], description="Camelot (8A) or classic (Am, A minor, G#m, Abm) keys"
    )
    compatible_with_key: str | None = Field(
        default=None, description="Only keys that mix with this one (same, +/-1, relative)"
    )
    rating_min: int | None = Field(default=None, ge=0, le=5)
    rating_max: int | None = Field(default=None, ge=0, le=5)
    colours: list[str] = Field(default=[], description="Colour names, e.g. Red, Aqua")
    my_tags_all: list[str] = []
    my_tags_any: list[str] = []
    my_tags_none: list[str] = []
    in_playlists: list[str] = Field(
        default=[], description='Playlist path "Folder/Sub/Name" or a unique playlist name'
    )
    not_in_any_playlist: bool = False
    formats: list[Format] = []
    analysed: bool | None = None
    added_after: date | None = Field(default=None, description="Inclusive")
    added_before: date | None = Field(default=None, description="Inclusive")
    played_since: date | None = Field(
        default=None,
        description="Played out on or after this date (in a Rekordbox history session)",
    )
    not_played_since: date | None = Field(
        default=None,
        description="Not played out on or after this date (no history session since)",
    )
    play_count_min: int | None = Field(default=None, ge=0)
    play_count_max: int | None = Field(default=None, ge=0, description="0 means never played")
    length_min_s: int | None = Field(default=None, ge=0)
    length_max_s: int | None = Field(default=None, ge=0)
    track_ids: list[str] = []
    exclude_track_ids: list[str] = []
    sort: list[SortSpec] = Field(default=[], description="Default: artist, then title")
    limit: int | None = Field(default=None, ge=1, description="At most page_size (default 50)")
    offset: int = Field(default=0, ge=0)
