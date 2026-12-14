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
- **Verse**: a Verse phrase; **Bridge**: a Bridge phrase (mid and low mood;
  "Verse 1" and "Verse 2" are different phrases, so each starts a run).

With every section, a memory cue marks every phrase change (D-41).

Phrases start on a downbeat, so every cue sits on the first beat of a bar.

Memory cues get every point. Hot cues get the points a hot cue pattern picks
(`hot_cue_patterns`, then `assign_pads`, D-41). Every point gets a colour
from the chosen scheme (`cue_schemes`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from trackchat.core.cue_schemes import (
    Scheme,
    bars_before_name,
    bars_left_name,
    colour_for,
    parse_bars_left,
)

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


SECTIONS = ("verse", "build", "drop", "breakdown", "chorus", "bridge")
#: Sections added when the caller doesn't say: all of them (D-39).
DEFAULT_SECTIONS = ("build", "drop", "breakdown", "chorus")


def _section(name: str, mood: str | None) -> tuple[str, str] | None:
    """(section, point name) for a phrase name, or None (Intro, Outro)."""
    if name.startswith("Verse"):
        return "verse", "Verse"
    if name == "Bridge":
        return "bridge", "Bridge"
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
    #: Bar points on the same beat, named for the phrase instead (D-41):
    #: ("Intro end",) or ("32 bars left",).
    also: tuple[str, ...] = ()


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


def assign_pads(
    beat_ms: Sequence[int],
    pads: Sequence[tuple[int, NewCue]],
    hot_cues: Sequence[tuple[str, int, int]],
) -> HotCuePlan:
    """Check each (Kind, point) of a hot cue pattern's layout against the track's
    hot cues (`hot_cue_patterns.layout`).

    `hot_cues` are the track's (ID, Kind, InMsec). A point with a hot cue on
    any pad within MIN_GAP_BEATS already has one: it is kept as it is. A
    point whose pad holds another cue is a conflict.
    """
    by_pad = {kind: (cid, nearest_beat(beat_ms, ms)) for cid, kind, ms in hot_cues}
    covered_beats = [b for _, b in by_pad.values()]
    add: list[tuple[int, NewCue]] = []
    conflicts: list[tuple[int, NewCue, str]] = []
    for pad, point in pads:
        if any(abs(point.beat - b) < MIN_GAP_BEATS for b in covered_beats):
            continue
        if pad in by_pad:
            conflicts.append((pad, point, by_pad[pad][0]))
        else:
            add.append((pad, point))
    return HotCuePlan(add, conflicts)


def phrase_starts(phrases: Sequence[PhraseMark], mood: str | None) -> dict[int, str]:
    """Beat -> the name of the phrase run starting there, numbered across the track."""
    if not phrases:
        return {}
    starts = dict(section_points(phrases, mood, SECTIONS))
    starts[phrases[0].beat] = "Intro"
    o = _closing_start(phrases, "Outro")
    if o is not None and o > 0:
        starts[phrases[o].beat] = "Outro"
    return starts


def lead_ins(
    beat_ms: Sequence[int],
    targets: Sequence[NewCue],
    lead_bars: Sequence[int],
    taken_ms: Sequence[int],
    starts: dict[int, str],
    scheme: Scheme | None = None,
) -> list[NewCue]:
    """Memory cues N bars before each hot cue point (FR-115, D-42).

    `targets` are the points a hot cue pattern puts on pads. A lead-in is
    left out before the first beat, or within MIN_GAP_BEATS of a cue in
    `taken_ms` (the track's memory and hot cues and the memory cues being
    added) or of a lead-in kept before it. One on a phrase start is named for
    the phrase (D-41) and keeps its bar name in `also`."""
    taken = [nearest_beat(beat_ms, ms) for ms in taken_ms]
    out: list[NewCue] = []
    for target in sorted(targets, key=lambda t: t.ms):
        for bars in sorted(set(lead_bars), reverse=True):
            beat = target.beat - bars * BEATS_PER_BAR
            if not 1 <= beat <= len(beat_ms):
                continue
            if any(abs(beat - b) < MIN_GAP_BEATS for b in taken):
                continue
            own = bars_before_name(bars, target.comment)
            at = next((b for b in starts if abs(b - beat) < MIN_GAP_BEATS), None)
            name, also, beat = (own, (), beat) if at is None else (starts[at], (own,), at)
            colour = None if scheme is None else colour_for(name, (), scheme, lead_in=lead_bars)
            taken.append(beat)
            out.append(NewCue(beat_ms[beat - 1], beat, name, colour, also))
    out.sort(key=lambda c: c.ms)
    return out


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

    A cue is named for the phrase that starts on its beat (D-41): the Intro
    end is always a phrase start ("Build", "Drop", "Verse"), and an N bars
    left point within 2 beats of one takes the phrase's name and beat. The
    bar point is kept in `also`. Only a bar point with no phrase start keeps
    its own name ("16 bars left")."""
    if not beat_ms or not phrases:
        return []
    last = len(beat_ms)
    end = min(end_beat, last) if end_beat > 0 else last
    # Every phrase start's name, numbered across the track (whatever sections
    # are wanted, so "Drop 2" is the second drop either way).
    starts = phrase_starts(phrases, mood)
    o = _closing_start(phrases, "Outro")

    def phrase_at(beat: int) -> int | None:
        return next((b for b in starts if abs(b - beat) < MIN_GAP_BEATS), None)

    wanted: list[tuple[int, str, tuple[str, ...]]] = [(phrases[0].beat, "Intro", ())]
    if intro_end and phrases[0].name == "Intro":
        i = _run_end(phrases, "Intro")
        if i is not None:
            b = phrases[i].beat
            wanted.append((b, starts.get(b, "Intro end"), ("Intro end",)))
    if o is not None and o > 0:
        wanted.append((phrases[o].beat, "Outro", ()))
    for bars in sorted(set(bars_left), reverse=True):
        b = end - bars * BEATS_PER_BAR
        at = phrase_at(b)
        if at is None:
            wanted.append((b, bars_left_name(bars), ()))
        else:
            wanted.append((at, starts[at], (bars_left_name(bars),)))
    wanted += [(b, n, ()) for b, n in section_points(phrases, mood, sections)]

    merged: list[tuple[int, str, tuple[str, ...]]] = []
    for beat, name, also in wanted:  # one cue per spot; the phrase name wins
        i = next((k for k, m in enumerate(merged) if abs(m[0] - beat) < MIN_GAP_BEATS), None)
        if i is None:
            merged.append((beat, name, also))
        else:
            b0, n0, a0 = merged[i]
            keep = n0 if parse_bars_left(n0) is None else name
            merged[i] = (b0, keep, tuple(dict.fromkeys((*a0, *also))))

    taken = [nearest_beat(beat_ms, ms) for ms in memory_cue_ms]
    out: list[NewCue] = []
    for beat, comment, also in merged:
        if not 1 <= beat <= last:
            continue
        if any(abs(beat - b) < MIN_GAP_BEATS for b in taken):
            continue
        taken.append(beat)
        colour = None if scheme is None else colour_for(comment, bars_left, scheme)
        out.append(NewCue(beat_ms[beat - 1], beat, comment, colour, also))
    out.sort(key=lambda c: c.ms)
    return out


def frames(ms: int) -> int:
    """Rekordbox's `InFrame`: 1/150 s frames, rounded down (survey, "Cues")."""
    return ms * 150 // 1000
