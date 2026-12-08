"""Playlist and My Tag views (spec §8.1, FR-14, FR-23)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from trackchat.core.track import PlaylistKind


class PlaylistNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    path: str
    kind: PlaylistKind
    depth: int  # 0 = top level, relative to under_path
    #: Tracks in a playlist; matches of a smart playlist (only when counted);
    #: direct children of a folder.
    count: int | None


class PlaylistList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    offset: int
    #: Depth-first, in Rekordbox's order.
    playlists: list[PlaylistNode]


class MyTagEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    track_count: int


class MyTagSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    tags: list[MyTagEntry]


class MyTagTree(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sections: list[MyTagSection]


# --- plan_playlist_change actions (spec §8.3) --------------------------------


class _Action(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreatePlaylist(_Action):
    action: Literal["create"]
    name: str = Field(min_length=1)
    parent_path: str | None = Field(default=None, description="Folder to create it in")
    track_ids: list[str] = Field(default=[], description="Tracks to add, in this order")


class CreateFolder(_Action):
    action: Literal["create_folder"]
    name: str = Field(min_length=1)
    parent_path: str | None = None


class AddTracks(_Action):
    action: Literal["add_tracks"]
    playlist: str
    track_ids: list[str] = Field(min_length=1)
    position: int | None = Field(default=None, ge=1, description="1 = first; default: at the end")


class RemoveTracks(_Action):
    action: Literal["remove_tracks"]
    playlist: str
    track_ids: list[str] = Field(min_length=1)


class Reorder(_Action):
    action: Literal["reorder"]
    playlist: str
    ordered_track_ids: list[str] = Field(
        min_length=1, description="Every track now in the playlist, in the new order"
    )


class Rename(_Action):
    action: Literal["rename"]
    playlist: str
    new_name: str = Field(min_length=1)


class Move(_Action):
    action: Literal["move"]
    playlist: str
    new_parent_path: str | None = Field(
        default=None, description="Folder to move into; omit to reorder within the same folder"
    )
    position: int | None = Field(default=None, ge=1, description="1 = first in the folder")


class Delete(_Action):
    action: Literal["delete"]
    playlist: str
    recursive: bool = Field(
        default=False, description="Required to delete a folder that is not empty"
    )


SmartProperty = Literal[
    "artist",
    "album",
    "albumArtist",
    "originalArtist",
    "bpm",
    "grouping",
    "comments",
    "producer",
    "stockDate",
    "dateCreated",
    "counter",
    "fileName",
    "genre",
    "key",
    "label",
    "myTag",
    "rating",
    "dateReleased",
    "remixedBy",
    "duration",
    "name",
    "year",
]
SmartOperator = Literal[
    "equal",
    "not_equal",
    "greater",
    "less",
    "in_range",
    "in_last",
    "not_in_last",
    "contains",
    "not_contains",
    "starts_with",
    "ends_with",
]


class SmartCondition(BaseModel):
    """One rule. stockDate is the date added, counter the play count, grouping the colour,
    duration in seconds, dates as YYYY-MM-DD, bpm in real BPM, myTag a My Tag name."""

    model_config = ConfigDict(extra="forbid")

    property: SmartProperty
    operator: SmartOperator
    value: str | float
    value2: str | float | None = Field(default=None, description="Upper bound for in_range")
    unit: Literal["day", "month"] | None = Field(
        default=None, description="For in_last and not_in_last"
    )


class CreateSmart(_Action):
    action: Literal["create_smart"]
    name: str = Field(min_length=1)
    parent_path: str | None = None
    match: Literal["all", "any"] = "all"
    conditions: list[SmartCondition] = Field(min_length=1)


class Duplicate(_Action):
    action: Literal["duplicate"]
    playlist: str
    new_name: str = Field(min_length=1)
    parent_path: str | None = Field(default=None, description="Default: the same folder")


class Merge(_Action):
    action: Literal["merge"]
    sources: list[str] = Field(min_length=2, description="Playlists to combine, in this order")
    target_name: str = Field(min_length=1)
    parent_path: str | None = None


class ReplaceTrack(_Action):
    action: Literal["replace_track"]
    track_id: str = Field(description="The copy to take out, e.g. a low-bitrate MP3")
    with_track_id: str = Field(description="The copy to put in its place")
    playlists: list[str] = Field(
        default=[], description="Only these playlists; default: every playlist with track_id"
    )


PlaylistAction = Annotated[
    CreatePlaylist
    | CreateFolder
    | CreateSmart
    | AddTracks
    | RemoveTracks
    | Reorder
    | Rename
    | Move
    | Delete
    | Duplicate
    | Merge
    | ReplaceTrack,
    Field(discriminator="action"),
]
