"""Playlist and My Tag views (spec §8.1, FR-14, FR-23)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from claude_rekordbox.core.track import PlaylistKind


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
