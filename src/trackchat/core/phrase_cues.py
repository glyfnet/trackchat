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

With `sections` (FR-108, D-37), the start of each run of a section phrase is
a point too, numbered from the second on ("Drop", "Drop 2"):

- **Build**: an Up phrase; **Breakdown**: a Down phrase (high mood).
- **Drop**: a Chorus phrase of a high-mood track (Rekordbox's EDM mood,
  where the chorus is the drop); **Chorus**: a Chorus phrase of a mid or
  low-mood track (songs with verses).

Phrases start on a downbeat, so every cue sits on the first beat of a bar.

The same points can go on hot cue pads (`pick_for_pads`, then `assign_pads`),
and every point gets a colour from the chosen scheme (`cue_schemes`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from trackchat.core.cue_schemes import Scheme, bars_left_name, colour_for, role_of

#: Two cues closer than this many beats are one cue.
MIN_GAP_BEATS = 2
DEFAULT_BARS_LEFT = (32, 16)
BEATS_PER_BAR = 4


@dataclass(frozen=True)
class PhraseMark:
    beat: int  # 1-based into the beat grid
    name: str


#: Colour names to Rekordbox's numbers (community-reported, survey "Cue colours"):
#: a memory cue's `Color`, and a hot cue's `ColorTableIndex` (hot cue palette).
MEMORY_COLOR = {
    "pink": 0,
    "red": 1,
    "orange": 2,
    "yellow": 3,
    "green": 4,
    "aqua": 5,
    "blue": 6,
    "purple": 7,
}
HOT_CUE_COLOR = {
    "pink": 45,
    "red": 42,
    "orange": 38,
    "yellow": 32,
    "green": 22,
    "aqua": 14,
    "blue": 1,
    "purple": 56,
}
#: Hot cue Kinds in pad order A to H (4 is unused, survey "Cues").
PADS = (1, 2, 3, 5, 6, 7, 8, 9)
PAD_LETTERS = dict(zip(PADS, "ABCDEFGH", strict=True))


SECTIONS = ("build", "drop", "breakdown", "chorus")
#: Sections added when the caller doesn't say: what a DJ skips to.
DEFAULT_SECTIONS = ("drop", "breakdown", "chorus")


def _section(name: str, mood: str | None) -> tuple[str, str] | None:
    """(section, point name) for a phrase name, or None."""
    if name == "Up":
        return "build", "Build"
    if name == "Down":
        return "breakdown", "Breakdown"
    if name == "Chorus":
        return ("drop", "Drop") if mood == "high" else ("chorus", "Chorus")
    return None


def section_points(
    phrases: Sequence[PhraseMark], mood: str | None, sections: Sequence[str]
) -> list[tuple[int, str]]:
    """(beat, name) at the start of each run of a wanted section phrase."""
    out: list[tuple[int, str]] = []
    seen: dict[str, int] = {}
    prev = None
    for p in phrases:
        sec = _section(p.name, mood)
        if sec is not None and p.name != prev and sec[0] in sections:
            n = seen.get(sec[1], 0) + 1
            seen[sec[1]] = n
            out.append((p.beat, sec[1] if n == 1 else f"{sec[1]} {n}"))
        prev = p.name
    return out


@dataclass(frozen=True)
class NewCue:
    ms: int
    beat: int
    comment: str
    colour: str | None = None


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


def nearest_beat(beat_ms: Sequence[int], ms: int) -> int:
    """The 1-based beat nearest to a time."""
    lo, hi = 0, len(beat_ms) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if beat_ms[mid] < ms:
            lo = mid + 1
        else:
            hi = mid
    if lo > 0 and abs(beat_ms[lo - 1] - ms) <= abs(beat_ms[lo] - ms):
        lo -= 1
    return lo + 1


@dataclass(frozen=True)
class HotCuePlan:
    add: list[tuple[int, NewCue]]  # (Kind, cue)
    #: (Kind, cue, the existing hot cue's ID) where the pad is taken by another cue.
    conflicts: list[tuple[int, NewCue, str]]


#: Which points get a pad when there are more than eight (lower first).
_PAD_TIER = {"Intro": 0, "Drop": 1, "Chorus": 1, "Outro": 2, "Breakdown": 3, "Intro end": 4}


def _pad_rank(point: NewCue) -> tuple[int, int]:
    role = role_of(point.comment)
    if role is None:  # the countdown: last, nearest the end first
        return (8, -point.ms)
    repeat = point.comment != role
    if role == "Build":
        return (6 if not repeat else 7, point.ms)
    if repeat:
        return (5, point.ms)
    return (_PAD_TIER[role], point.ms)


def pick_for_pads(points: Sequence[NewCue], n: int = len(PADS)) -> list[NewCue]:
    """At most `n` points, in time order: the Intro, the first Drop or Chorus,
    the Outro, the first Breakdown and the Intro end first, then later
    sections, builds and the countdown."""
    ranked = sorted(points, key=_pad_rank)
    return sorted(ranked[:n], key=lambda p: p.ms)


def assign_pads(
    beat_ms: Sequence[int],
    points: Sequence[NewCue],
    hot_cues: Sequence[tuple[str, int, int]],
) -> HotCuePlan:
    """Pads for the points, in time order from A (the maintainer's choice, D-36).

    `hot_cues` are the track's (ID, Kind, InMsec). A point with a hot cue
    within MIN_GAP_BEATS already has one: it is kept as it is, and the point
    still uses up its pad in the order. A point whose pad holds another cue is
    a conflict. Points after pad H are left out.
    """
    by_pad = {kind: (cid, nearest_beat(beat_ms, ms)) for cid, kind, ms in hot_cues}
    covered_beats = [b for _, b in by_pad.values()]
    add: list[tuple[int, NewCue]] = []
    conflicts: list[tuple[int, NewCue, str]] = []
    for pad, point in zip(PADS, points, strict=False):
        if any(abs(point.beat - b) < MIN_GAP_BEATS for b in covered_beats):
            continue
        if pad in by_pad:
            conflicts.append((pad, point, by_pad[pad][0]))
        else:
            add.append((pad, point))
    return HotCuePlan(add, conflicts)


def plan_cues(
    beat_ms: Sequence[int],
    phrases: Sequence[PhraseMark],
    end_beat: int,
    memory_cue_ms: Sequence[int] = (),
    *,
    bars_left: Sequence[int] = DEFAULT_BARS_LEFT,
    intro_end: bool = True,
    mood: str | None = None,
    sections: Sequence[str] = (),
    scheme: Scheme | None = None,
) -> list[NewCue]:
    """The cues to add, in time order, coloured by `scheme` (None: uncoloured).
    Mix points come before sections, so a section on a mix point is left out."""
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
        wanted.append((end - bars * BEATS_PER_BAR, bars_left_name(bars)))
    wanted += section_points(phrases, mood, sections)

    taken = [nearest_beat(beat_ms, ms) for ms in memory_cue_ms]
    out: list[NewCue] = []
    for beat, comment in wanted:
        if not 1 <= beat <= last:
            continue
        if any(abs(beat - b) < MIN_GAP_BEATS for b in taken):
            continue
        taken.append(beat)
        colour = None if scheme is None else colour_for(comment, bars_left, scheme)
        out.append(NewCue(beat_ms[beat - 1], beat, comment, colour))
    out.sort(key=lambda c: c.ms)
    return out


def frames(ms: int) -> int:
    """Rekordbox's `InFrame`: 1/150 s frames, rounded down (survey, "Cues")."""
    return ms * 150 // 1000
