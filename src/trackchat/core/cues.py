"""Duplicate cue points (spec §9.15, FR-95). Pure.

Rekordbox keeps each cue as a `djmdCue` row and again in the track's
`contentCue` JSON (survey, "Cues"). `Kind` 0 is a memory cue; 1 to 3 and 5
to 9 are hot cues A to H (4 is unused). Two cues are duplicates when they are
the same type (both hot or both memory), within the tolerance of each other,
and the same shape: both points, or loops of the same length. With
`include_memory_at_hot_cues`, a memory cue at a hot cue's position is a
duplicate too, and the hot cue is kept.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

#: Kind -> hot cue letter.
HOT_CUE_LETTERS = {1: "A", 2: "B", 3: "C", 5: "D", 6: "E", 7: "F", 8: "G", 9: "H"}
DEFAULT_TOLERANCE_MS = 10
MAX_TOLERANCE_MS = 500


@dataclass(frozen=True)
class Cue:
    id: str
    track_id: str
    kind: int
    in_ms: int
    out_ms: int  # -1 for a point cue
    comment: str = ""
    colour: int | None = None  # ColorTableIndex
    color: int | None = None  # Color: a memory cue's colour 0-7; -1 or 255 for none

    @property
    def coloured(self) -> bool:
        if self.is_hot:
            return bool(self.colour)
        return self.color is not None and 0 <= self.color <= 7

    @property
    def is_hot(self) -> bool:
        return self.kind != 0

    @property
    def is_loop(self) -> bool:
        return self.out_ms >= 0 and self.out_ms > self.in_ms

    @property
    def label(self) -> str:
        if not self.is_hot:
            return "memory cue"
        return f"hot cue {HOT_CUE_LETTERS.get(self.kind, str(self.kind))}"


@dataclass(frozen=True)
class Duplicate:
    keep: Cue
    remove: Cue


def same_shape(a: Cue, b: Cue, tolerance_ms: int) -> bool:
    if a.is_loop != b.is_loop:
        return False
    if a.is_loop:
        return abs((a.out_ms - a.in_ms) - (b.out_ms - b.in_ms)) <= tolerance_ms
    return True


def _rank(c: Cue) -> tuple[int, int, int, str]:
    """Which cue of a set to keep: hot before memory, then the lowest slot, then earliest."""
    return (0 if c.is_hot else 1, c.kind, c.in_ms, c.id)


def find_duplicates(
    cues: Iterable[Cue],
    tolerance_ms: int = DEFAULT_TOLERANCE_MS,
    include_memory_at_hot_cues: bool = False,
) -> dict[str, list[Duplicate]]:
    """Track ID -> the cues to remove, each with the cue it duplicates."""
    by_track: dict[str, list[Cue]] = defaultdict(list)
    for c in cues:
        by_track[c.track_id].append(c)
    out: dict[str, list[Duplicate]] = {}
    for tid, track_cues in by_track.items():
        found = _track_duplicates(track_cues, tolerance_ms, include_memory_at_hot_cues)
        if found:
            out[tid] = found
    return out


def _track_duplicates(
    cues: Sequence[Cue], tolerance_ms: int, include_memory_at_hot_cues: bool
) -> list[Duplicate]:
    kept: list[Cue] = []
    out: list[Duplicate] = []
    for c in sorted(cues, key=_rank):
        match = next(
            (
                k
                for k in kept
                if abs(k.in_ms - c.in_ms) <= tolerance_ms
                and same_shape(k, c, tolerance_ms)
                and (k.is_hot == c.is_hot or (include_memory_at_hot_cues and k.is_hot))
            ),
            None,
        )
        if match is None:
            kept.append(c)
        else:
            out.append(Duplicate(keep=match, remove=c))
    return sorted(out, key=lambda d: (d.remove.in_ms, d.remove.kind))


def position(ms: int) -> str:
    """m:ss.mmm, as Rekordbox shows cue times."""
    m, rest = divmod(max(ms, 0), 60_000)
    return f"{m}:{rest // 1000:02d}.{rest % 1000:03d}"
