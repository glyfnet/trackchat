"""Quality audit: low-bitrate copies and better copies of them (spec §9.8, FR-84). Pure."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from trackchat.core.duplicates import duplicate_key
from trackchat.core.gig import LOSSY, is_alac
from trackchat.core.track import IndexedTrack


def lossless(t: IndexedTrack) -> bool:
    return t.format in {"flac", "wav", "aiff"} or is_alac(t)


def low_bitrate(t: IndexedTrack, min_bitrate: int) -> bool:
    return t.format in LOSSY and not is_alac(t) and bool(t.bitrate) and t.bitrate < min_bitrate  # type: ignore[operator]


def better(candidate: IndexedTrack, than: IndexedTrack) -> bool:
    if lossless(candidate):
        return True
    return (candidate.bitrate or 0) > (than.bitrate or 0) and candidate.format in LOSSY


@dataclass(frozen=True)
class LowQuality:
    track: IndexedTrack
    better_copies: tuple[IndexedTrack, ...]  # best first; only files that exist


def audit(
    tracks: Iterable[IndexedTrack],
    library: Iterable[IndexedTrack],
    *,
    min_bitrate: int,
    exists: Callable[[IndexedTrack], bool],
) -> list[LowQuality]:
    """Each low-bitrate track in `tracks`, with better copies from the whole library."""
    by_key: dict[str, list[IndexedTrack]] = defaultdict(list)
    for t in library:
        if (k := duplicate_key(t)) is not None:
            by_key[k].append(t)
    out: list[LowQuality] = []
    for t in tracks:
        if not low_bitrate(t, min_bitrate):
            continue
        k = duplicate_key(t)
        copies = [
            c
            for c in (by_key.get(k, []) if k else [])
            if c.id != t.id and better(c, t) and exists(c)
        ]
        copies.sort(key=lambda c: (not lossless(c), -(c.bitrate or 0), c.id))
        out.append(LowQuality(t, tuple(copies)))
    return out
