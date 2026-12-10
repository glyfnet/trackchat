"""Read the beat grid and phrases from a track's Rekordbox analysis files
(spec §6.6, FR-103, D-35). Read-only.

TrackChat's own reader of two tags: `PQTZ` (beat grid, in the `.DAT` file)
and `PSSI` (song structure, "phrases", in the `.EXT` file). pyrekordbox
0.4.4's `AnlzFile` refuses whole files that hold a tag it can't parse,
which Rekordbox 7 writes (survey, "Analysis files"), so each tag is found
by walking the tag headers and only these two are decoded. Layouts follow
the Deep Symmetry analysis documentation and pyrekordbox's structs.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

#: The PSSI mask Rekordbox applies on export (pyrekordbox `anlz/file.py`).
_XOR_MASK = bytes.fromhex("CBE1EEFAE5EEADEEE9D2E9EBE1E9F3E8E9F4E1")

#: Phrase names by mood (1 high, 2 mid, 3 low) and kind.
PHRASES: dict[int, dict[int, str]] = {
    1: {1: "Intro", 2: "Up", 3: "Down", 5: "Chorus", 6: "Outro"},
    2: {
        1: "Intro",
        2: "Verse 1",
        3: "Verse 2",
        4: "Verse 3",
        5: "Verse 4",
        6: "Verse 5",
        7: "Verse 6",
        8: "Bridge",
        9: "Chorus",
        10: "Outro",
    },
    3: {
        1: "Intro",
        2: "Verse 1",
        3: "Verse 1",
        4: "Verse 1",
        5: "Verse 2",
        6: "Verse 2",
        7: "Verse 2",
        8: "Bridge",
        9: "Chorus",
        10: "Outro",
    },
}
MOODS = {1: "high", 2: "mid", 3: "low"}


class AnlzError(ValueError):
    """The file isn't an analysis file, or a tag is cut short."""


@dataclass(frozen=True)
class Beat:
    number: int  # position in the bar, 1 to 4
    bpm: float
    ms: int  # from the start of the file


@dataclass(frozen=True)
class Phrase:
    beat: int  # the beat it starts on, 1-based into the beat grid
    kind: int
    name: str


@dataclass(frozen=True)
class Structure:
    mood: str
    end_beat: int  # the beat the last phrase ends on
    phrases: tuple[Phrase, ...]


def tags(data: bytes) -> dict[str, bytes]:
    """Tag type -> the tag's bytes (header included); the first of each type."""
    if data[:4] != b"PMAI" or len(data) < 12:
        raise AnlzError("not a Rekordbox analysis file")
    len_header, len_file = struct.unpack_from(">II", data, 4)
    out: dict[str, bytes] = {}
    i = len_header
    end = min(len_file, len(data))
    while i + 12 <= end:
        kind = data[i : i + 4].decode("ascii", "replace")
        len_tag = struct.unpack_from(">I", data, i + 8)[0]
        if len_tag < 12 or i + len_tag > end:
            raise AnlzError(f"tag {kind} is cut short")
        out.setdefault(kind, data[i : i + len_tag])
        i += len_tag
    return out


def beat_grid(tag: bytes) -> list[Beat]:
    len_header = struct.unpack_from(">I", tag, 4)[0]
    count = struct.unpack_from(">I", tag, 20)[0]
    if len_header + 8 * count > len(tag):
        raise AnlzError("beat grid is cut short")
    out = []
    for n in range(count):
        number, tempo, ms = struct.unpack_from(">HHI", tag, len_header + 8 * n)
        out.append(Beat(number, tempo / 100, ms))
    return out


def structure(tag: bytes) -> Structure:
    raw = bytearray(tag)
    if len(raw) < 32:
        raise AnlzError("phrase tag is cut short")
    count, mood = struct.unpack_from(">HH", raw, 16)
    if not 1 <= mood <= 3:  # masked, as Rekordbox exports it
        for x in range(len(raw) - 18):
            raw[18 + x] ^= (_XOR_MASK[x % len(_XOR_MASK)] + count) & 0xFF
        mood = struct.unpack_from(">H", raw, 18)[0]
        if not 1 <= mood <= 3:
            raise AnlzError(f"unknown phrase mood {mood}")
    end_beat = struct.unpack_from(">H", raw, 26)[0]
    len_header = struct.unpack_from(">I", raw, 4)[0]
    if len_header + 24 * count > len(raw):
        raise AnlzError("phrase list is cut short")
    names = PHRASES[mood]
    phrases = []
    for n in range(count):
        _index, beat, kind = struct.unpack_from(">HHH", raw, len_header + 24 * n)
        phrases.append(Phrase(beat, kind, names.get(kind, f"Phrase {kind}")))
    return Structure(MOODS[mood], end_beat, tuple(phrases))


@dataclass(frozen=True)
class Analysis:
    beats: list[Beat]
    structure: Structure | None  # None: no phrase analysis


def read_analysis(dat: Path) -> Analysis | None:
    """The beat grid from `dat` and the phrases from the `.EXT` beside it.
    None when there is no beat grid."""
    grid_tag = tags(dat.read_bytes()).get("PQTZ")
    if grid_tag is None:
        return None
    beats = beat_grid(grid_tag)
    if not beats:
        return None
    ext = dat.with_suffix(".EXT")
    phrases = None
    if ext.is_file():
        tag = tags(ext.read_bytes()).get("PSSI")
        if tag is not None:
            phrases = structure(tag)
    return Analysis(beats, phrases)
