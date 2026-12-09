"""The values a field actually holds, with counts (spec §9.10, FR-87). Pure.

Spellings that differ only in case or accents are one value, shown in its
most common spelling, so the list matches how search compares text.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from difflib import SequenceMatcher
from typing import Literal

from trackchat.core.textsearch import words
from trackchat.core.track import IndexedTrack, normalise

ValueField = Literal[
    "genre",
    "artist",
    "album",
    "label",
    "remixer",
    "my_tag",
    "colour",
    "key",
    "format",
    "year",
    "comment_word",
]
ValueSort = Literal["count", "name"]
SUGGEST_MIN_RATIO = 0.75
SUGGEST_MAX = 10

_ONE: dict[str, Callable[[IndexedTrack], str | None]] = {
    "genre": lambda t: t.genre,
    "artist": lambda t: t.artist,
    "album": lambda t: t.album,
    "label": lambda t: t.label,
    "remixer": lambda t: t.remixer,
    "colour": lambda t: t.colour,
    "key": lambda t: t.key.camelot if t.key else None,
    "format": lambda t: t.format,
    "year": lambda t: str(t.release_year) if t.release_year else None,
}


def _raw(t: IndexedTrack, field: ValueField) -> Iterable[str]:
    if field == "my_tag":
        return t.my_tags
    if field == "comment_word":
        return [w for w in words(t.comment) if len(w) >= 3 and not w.isdigit()]
    value = _ONE[field](t)
    return [value] if value and value.strip() else []


def count_values(
    tracks: Iterable[IndexedTrack],
    field: ValueField,
    known: Iterable[str] = (),
    exact_spelling: bool = False,
) -> dict[str, int]:
    """Value -> number of tracks holding it. `known` adds names with no tracks (My Tags).

    With `exact_spelling`, "Deep House" and "Deep house" stay separate, so
    near-duplicates can be found and fixed (FR-64).
    """
    fold: Callable[[str], str] = (lambda v: v) if exact_spelling else normalise
    counts: Counter[str] = Counter()
    spellings: dict[str, Counter[str]] = {}
    for t in tracks:
        for raw in set(_raw(t, field)):
            value = raw.strip()
            key = fold(value)
            counts[key] += 1
            spellings.setdefault(key, Counter())[value] += 1
    for name in known:
        key = fold(name.strip())
        if key not in counts:
            counts[key] = 0
            spellings[key] = Counter({name.strip(): 1})
    return {spellings[k].most_common(1)[0][0]: n for k, n in counts.items()}


def ordered(counts: dict[str, int], sort: ValueSort) -> list[tuple[str, int]]:
    by_name = sorted(counts.items(), key=lambda kv: normalise(kv[0]))
    if sort == "name":
        return by_name
    return sorted(by_name, key=lambda kv: -kv[1])


def containing(counts: dict[str, int], text: str) -> dict[str, int]:
    needle = normalise(text)
    return {v: n for v, n in counts.items() if needle in normalise(v)}


def suggestions(counts: dict[str, int], text: str) -> list[tuple[str, int]]:
    """Values spelled like `text`, closest first, for when nothing contains it."""
    needle = normalise(text)
    scored: list[tuple[float, str, int]] = []
    for value, n in counts.items():
        norm = normalise(value)
        best = max(
            (SequenceMatcher(None, needle, part).ratio() for part in [norm, *words(norm)]),
            default=0.0,
        )
        if best >= SUGGEST_MIN_RATIO:
            scored.append((best, value, n))
    scored.sort(key=lambda s: (-s[0], -s[2], normalise(s[1])))
    return [(v, n) for _, v, n in scored[:SUGGEST_MAX]]
