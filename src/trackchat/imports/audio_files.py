"""Read downloaded audio files' tags and stream info (spec §9.17, FR-101).

Uses mutagen (already installed with rekordbox-edit) and never writes. A
file whose tags lack an artist or title falls back to its name, the
"Artist - Title (Mix).ext" form stores such as Beatport and record pools use.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import mutagen

from trackchat.core.track import Format, IndexedTrack
from trackchat.imports.zips import AUDIO

log = logging.getLogger("trackchat")

_FORMATS: dict[str, Format] = {
    ".mp3": "mp3",
    ".m4a": "m4a",
    ".aac": "m4a",
    ".mp4": "mp4",
    ".flac": "flac",
    ".wav": "wav",
    ".aif": "aiff",
    ".aiff": "aiff",
}
#: ID3 frames, for WAV and AIFF files, whose tags mutagen gives as ID3 only.
_ID3 = {"artist": "TPE1", "title": "TIT2", "remixer": "TPE4", "album": "TALB"}


def audio_paths(paths: list[Path], recurse: bool) -> list[Path]:
    """Audio files among `paths`; folders are listed (recursively if asked)."""
    out: list[Path] = []
    for p in paths:
        if p.is_dir():
            found = p.rglob("*") if recurse else p.iterdir()
            out.extend(sorted(f for f in found if f.is_file() and _is_audio(f)))
        elif p.is_file() and _is_audio(p):
            out.append(p)
    return list(dict.fromkeys(out))


def _is_audio(p: Path) -> bool:
    return p.suffix.lower() in AUDIO and not p.name.startswith("._")


def _tag(tags: Any, key: str) -> str:
    if tags is None:
        return ""
    try:
        value = tags.get(key)
        if value is None and key in _ID3:
            value = tags.get(_ID3[key])
    except Exception:
        return ""
    if value is None:
        return ""
    if hasattr(value, "text"):  # an ID3 frame
        value = value.text
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value).strip()


def from_name(name: str) -> tuple[str, str]:
    """ "Artist - Title (Mix)" -> (artist, title); underscores read as spaces."""
    stem = Path(name).stem.replace("_", " ").strip()
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        return artist.strip(), title.strip()
    return "", stem


def read(path: Path) -> IndexedTrack:
    """The file as a track record (id empty). Unreadable files keep only what
    their name says."""
    fmt = _FORMATS.get(path.suffix.lower(), "unknown")
    artist = title = remixer = album = ""
    bitrate: int | None = None
    length = 0
    sample_rate: int | None = None
    try:
        f = mutagen.File(path, easy=True)
        if f is None:
            f = mutagen.File(path)
    except Exception:
        log.info("could not read tags of %s", path.name)
        f = None
    if f is not None:
        artist, title = _tag(f.tags, "artist"), _tag(f.tags, "title")
        remixer, album = _tag(f.tags, "remixer"), _tag(f.tags, "album")
        info = getattr(f, "info", None)
        length = int(getattr(info, "length", 0) or 0)
        bps = getattr(info, "bitrate", None)
        bitrate = round(bps / 1000) if bps else None
        sample_rate = getattr(info, "sample_rate", None)
    if not artist or not title:
        name_artist, name_title = from_name(path.name)
        artist = artist or name_artist
        title = title or name_title
    return IndexedTrack(
        id="",
        title=title,
        artist=artist,
        remixer=remixer,
        album=album,
        format=fmt,
        bitrate=bitrate,
        length_s=length,
        sample_rate=sample_rate,
        path=str(path),
    )
