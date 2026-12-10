"""Memory cues from Rekordbox's phrase analysis (spec §9.18, FR-104, D-35). Pure.

For a track with a beat grid and phrases, the points are:

- **Intro**: the first beat of the first phrase.
- **Intro end**: the first beat after the opening Intro phrases (where a
  mix-in should be done), when the track has a phrase that isn't Intro.
- **Outro**: the first beat of the closing Outro phrases.
- **N bars left**: N bars (4 beats each) before the last phrase ends, for
  each N in `bars_left` (32 and 16 by default).

A point is dropped when it falls within `MIN_GAP_BEATS` of a memory cue the
track already has, or of a point kept before it. Hot cues don't count:
memory cues and hot cues are separate (D-32), and hot cue A usually sits on
the first beat, where the Intro memory cue goes too.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

#: Two cues closer than this many beats are one cue.
MIN_GAP_BEATS = 2
DEFAULT_BARS_LEFT = (32, 16)
BEATS_PER_BAR = 4


@dataclass(frozen=True)
class PhraseMark:
    beat: int  # 1-based into the beat grid
    name: str


@dataclass(frozen=True)
class NewCue:
    ms: int
    beat: int
    comment: str


def _run_end(phrases: Sequence[PhraseMark], name: str) -> int | None:
    """Index of the first phrase after the opening run of `name`."""
    i = 0
    while i < len(phrases) and phrases[i].name == name:
        i += 1
    return i if 0 < i < len(phrases) else None


def _closing_start(phrases: Sequence[PhraseMark], name: str) -> int | None:
    """Index of the first phrase of the closing run of `name`."""
    i = len(phrases)
    while i > 0 and phrases[i - 1].name == name:
        i -= 1
    return i if i < len(phrases) else None


def plan_cues(
    beat_ms: Sequence[int],
    phrases: Sequence[PhraseMark],
    end_beat: int,
    memory_cue_ms: Sequence[int] = (),
    *,
    bars_left: Sequence[int] = DEFAULT_BARS_LEFT,
    intro_end: bool = True,
) -> list[NewCue]:
    """The memory cues to add, in time order."""
    if not beat_ms or not phrases:
        return []
    last = len(beat_ms)
    end = min(end_beat, last) if end_beat > 0 else last

    wanted: list[tuple[int, str]] = [(phrases[0].beat, "Intro")]
    if intro_end and phrases[0].name == "Intro":
        i = _run_end(phrases, "Intro")
        if i is not None:
            wanted.append((phrases[i].beat, "Intro end"))
    o = _closing_start(phrases, "Outro")
    if o is not None and o > 0:
        wanted.append((phrases[o].beat, "Outro"))
    for bars in sorted(set(bars_left), reverse=True):
        wanted.append((end - bars * BEATS_PER_BAR, f"{bars} bars left"))

    def beat_of(ms: int) -> int:
        # The nearest beat to a time, for comparing with existing cues.
        lo, hi = 0, last - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if beat_ms[mid] < ms:
                lo = mid + 1
            else:
                hi = mid
        if lo > 0 and abs(beat_ms[lo - 1] - ms) <= abs(beat_ms[lo] - ms):
            lo -= 1
        return lo + 1

    taken = [beat_of(ms) for ms in memory_cue_ms]
    out: list[NewCue] = []
    for beat, comment in wanted:
        if not 1 <= beat <= last:
            continue
        if any(abs(beat - b) < MIN_GAP_BEATS for b in taken):
            continue
        taken.append(beat)
        out.append(NewCue(beat_ms[beat - 1], beat, comment))
    out.sort(key=lambda c: c.ms)
    return out


def frames(ms: int) -> int:
    """Rekordbox's `InFrame`: 1/150 s frames, rounded down (survey, "Cues")."""
    return ms * 150 // 1000
