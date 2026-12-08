"""The in-memory track and playlist records search runs on (spec §6.3, D-06). Pure."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from claude_rekordbox.core.keys import Key

Format = Literal["mp3", "mp4", "m4a", "flac", "wav", "aiff", "unknown"]
PlaylistKind = Literal["folder", "playlist", "smart"]

#: DjmdContent.FileType -> format (survey, "Database values").
FILE_TYPES: dict[int, Format] = {
    0: "mp3",
    1: "mp3",
    3: "mp4",
    4: "m4a",
    5: "flac",
    11: "wav",
    12: "aiff",
}


def normalise(text: str | None) -> str:
    """Casefold, strip accents, collapse whitespace: the form all text matching uses."""
    if not text:
        return ""
    folded = unicodedata.normalize("NFKD", text.casefold())
    stripped = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip()


@dataclass(frozen=True)
class IndexedTrack:
    id: str
    title: str = ""
    artist: str = ""
    album: str = ""
    genre: str = ""
    label: str = ""
    comment: str = ""
    composer: str = ""
    remixer: str = ""
    original_artist: str = ""
    bpm: float | None = None
    key: Key | None = None
    key_name: str | None = None  # the stored ScaleName, whatever its notation
    rating: int = 0
    colour: str | None = None
    my_tags: tuple[str, ...] = ()
    playlist_ids: tuple[str, ...] = ()
    format: Format = "unknown"
    analysed: bool = False
    added: date | None = None
    play_count: int = 0
    length_s: int = 0
    path: str = ""
    file_created: date | None = None
    isrc: str = ""
    release_year: int | None = None
    track_no: int | None = None
    disc_no: int | None = None
    bitrate: int | None = None
    sample_rate: int | None = None
    # Normalised copies for matching (filled by `with_search_fields`).
    n: dict[str, str] = field(default_factory=dict, compare=False, hash=False, repr=False)

    def with_search_fields(self) -> IndexedTrack:
        fields = ("title", "artist", "album", "genre", "label", "comment")
        norm = {f: normalise(getattr(self, f)) for f in fields}
        norm["text"] = " ".join(norm[f] for f in ("title", "artist", "album", "comment"))
        object.__setattr__(self, "n", norm)
        return self


@dataclass(frozen=True)
class PlaylistInfo:
    id: str
    name: str
    parent_id: str  # "root" at the top
    kind: PlaylistKind
    seq: int


def playlist_paths(playlists: dict[str, PlaylistInfo]) -> dict[str, str]:
    """Playlist ID -> "Folder/Sub/Name". Names containing '/' are kept as they are."""
    out: dict[str, str] = {}

    def path(pid: str, depth: int = 0) -> str:
        if pid in out:
            return out[pid]
        pl = playlists[pid]
        parent = playlists.get(pl.parent_id)
        p = pl.name if parent is None or depth > 64 else f"{path(parent.id, depth + 1)}/{pl.name}"
        out[pid] = p
        return p

    for pid in playlists:
        path(pid)
    return out
