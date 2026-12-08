"""Musical keys: parse Camelot or classic notation, compatibility, distance (spec §9.1).

Pure: no I/O. The 24-entry table below is the only place Camelot and
classic names are related.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Letter = Literal["A", "B"]
Relation = Literal["same", "+1", "-1", "relative", "clash"]

#: Camelot code -> (preferred classic name, pitch class 0=C .. 11=B, minor?)
_TABLE: dict[str, tuple[str, int, bool]] = {
    "1A": ("Abm", 8, True),
    "2A": ("Ebm", 3, True),
    "3A": ("Bbm", 10, True),
    "4A": ("Fm", 5, True),
    "5A": ("Cm", 0, True),
    "6A": ("Gm", 7, True),
    "7A": ("Dm", 2, True),
    "8A": ("Am", 9, True),
    "9A": ("Em", 4, True),
    "10A": ("Bm", 11, True),
    "11A": ("F#m", 6, True),
    "12A": ("Dbm", 1, True),
    "1B": ("B", 11, False),
    "2B": ("F#", 6, False),
    "3B": ("Db", 1, False),
    "4B": ("Ab", 8, False),
    "5B": ("Eb", 3, False),
    "6B": ("Bb", 10, False),
    "7B": ("F", 5, False),
    "8B": ("C", 0, False),
    "9B": ("G", 7, False),
    "10B": ("D", 2, False),
    "11B": ("A", 9, False),
    "12B": ("E", 4, False),
}
_BY_PITCH: dict[tuple[int, bool], str] = {(pc, m): code for code, (_, pc, m) in _TABLE.items()}

_NOTES = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_CAMELOT_RE = re.compile(r"^(1[0-2]|0?[1-9])\s*([ab])$", re.IGNORECASE)
_CLASSIC_RE = re.compile(
    r"^([a-g])\s*(#|♯|b|♭|sharp|flat)?\s*(m|min|minor|maj|major)?$", re.IGNORECASE
)


@dataclass(frozen=True, order=True)
class Key:
    number: int  # 1-12
    letter: Letter  # A = minor, B = major

    @property
    def camelot(self) -> str:
        return f"{self.number}{self.letter}"

    @property
    def classic(self) -> str:
        return _TABLE[self.camelot][0]

    @property
    def minor(self) -> bool:
        return self.letter == "A"

    def __str__(self) -> str:
        return self.camelot


def _key(code: str) -> Key:
    letter: Letter = "A" if code.endswith("A") else "B"
    return Key(int(code[:-1]), letter)


def parse_key(text: str | None) -> Key | None:
    """Parse '8A', '8a', 'Am', 'A minor', 'G#m', 'Abm', 'Gb' ... or return None."""
    if not text:
        return None
    s = text.strip()
    m = _CAMELOT_RE.match(s)
    if m:
        return Key(int(m.group(1)), "A" if m.group(2).upper() == "A" else "B")
    m = _CLASSIC_RE.match(s)
    if not m:
        return None
    note, accidental, mode = m.group(1).lower(), (m.group(2) or "").lower(), m.group(3)
    pitch = _NOTES[note]
    if accidental in ("#", "♯", "sharp"):
        pitch += 1
    elif accidental in ("b", "♭", "flat"):
        pitch -= 1
    minor = bool(mode) and mode.lower() in ("m", "min", "minor") and mode != "M"
    return _key(_BY_PITCH[(pitch % 12, minor)])


def all_keys() -> list[Key]:
    return [_key(code) for code in _TABLE]


def _shift(n: int, by: int) -> int:
    return (n - 1 + by) % 12 + 1


def compatible(key: Key) -> frozenset[Key]:
    """The key itself, one step either way on the wheel, and its relative (spec §9.1)."""
    other: Letter = "B" if key.letter == "A" else "A"
    return frozenset(
        {
            key,
            Key(_shift(key.number, 1), key.letter),
            Key(_shift(key.number, -1), key.letter),
            Key(key.number, other),
        }
    )


def key_distance(a: Key, b: Key) -> int:
    """Steps around the wheel, plus 1 if the letter differs."""
    d = abs(a.number - b.number) % 12
    return min(d, 12 - d) + (a.letter != b.letter)


def relation(a: Key, b: Key) -> Relation:
    if a == b:
        return "same"
    if a.letter == b.letter:
        if b.number == _shift(a.number, 1):
            return "+1"
        if b.number == _shift(a.number, -1):
            return "-1"
    if a.number == b.number:
        return "relative"
    return "clash"
