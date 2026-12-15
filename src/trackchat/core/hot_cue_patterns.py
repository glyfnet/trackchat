"""Hot cue patterns: which point goes on which pad (spec §9.18, FR-112, D-41). Pure.

Published hot cue guides agree on one thing, using the same pads for the
same jobs on every track, but not on the jobs. TrackChat offers several of
their layouts as named patterns; the user picks one (`list_hot_cue_patterns`)
and can save it (`save_cue_settings`).

A pattern picks from the phrase points (`phrase_cues.plan_cues(hot=True)`).
A point already on an earlier pad isn't used again, so a pad can stay empty:
the other pads keep their places. Rekordbox has no vocal detection, so a
guide's "vocal" or "hook" is read as the first Verse phrase (vocal tracks)
or else the first Build.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from trackchat.core.cue_schemes import role_of, split_name
from trackchat.core.phrase_cues import NewCue

#: Hot cue Kinds for pads A to H (4 is unused, survey "Cues").
PAD_KINDS = dict(zip("ABCDEFGH", (1, 2, 3, 5, 6, 7, 8, 9), strict=True))
DEFAULT_PATTERN = "trackchat_bank"
#: Points worth jumping to; the Intro end and the countdown are not.
JUMP_ROLES = frozenset({"Intro", "Drop", "Chorus", "Breakdown", "Build", "Outro"})


class _Points:
    """The points by what they are, each list in time order."""

    def __init__(self, points: Sequence[NewCue]) -> None:
        pts = sorted(points, key=lambda p: p.ms)

        def of(*roles: str) -> list[NewCue]:
            return [p for p in pts if role_of(p.comment) in roles]

        self.all = pts
        self.intro = of("Intro")
        self.drops = of("Drop", "Chorus")
        self.downs = of("Breakdown")
        self.builds = of("Build")
        self.verses = of("Verse")
        self.outro = of("Outro")
        self.intro_end = [
            p for p in pts if "Intro end" in p.also or "Intro end" in split_name(p.comment)
        ]

    @staticmethod
    def nth(items: list[NewCue], i: int, at_least: int = 0) -> NewCue | None:
        if len(items) < max(at_least, 1) or not -len(items) <= i < len(items):
            return None
        return items[i]

    def groove(self) -> NewCue | None:
        """The first verse, else the Intro end, unless the drop starts there."""
        found = [p for p in self.verses or self.intro_end if p not in self.drops]
        return found[0] if found else None

    def hook(self) -> NewCue | None:
        found = self.verses or self.builds
        return found[0] if found else None

    def drop_after_breakdown(self) -> NewCue | None:
        if self.downs:
            first_down = self.downs[0].ms
            later = [d for d in self.drops if d.ms > first_down]
            if later:
                return later[0]
        return self.nth(self.drops, 0)


Slots = dict[str, NewCue | None]


def _bank(p: _Points) -> Slots:
    return {
        "A": p.nth(p.intro, 0),
        "B": p.nth(p.drops, 0),
        "C": p.nth(p.downs, 0, at_least=2),
        "D": p.nth(p.drops, 1, at_least=2),
        "E": p.nth(p.drops, -2, at_least=4),
        "F": p.nth(p.drops, -1, at_least=3),
        "G": p.nth(p.downs, -1),
        "H": p.nth(p.outro, 0),
    }


def _bank_fill(p: _Points) -> list[NewCue]:
    return [*p.drops, *p.downs, *p.builds]


def _groove_bank(p: _Points) -> Slots:
    return {
        "A": p.nth(p.intro, 0),
        "B": p.groove(),
        "C": p.nth(p.drops, 0),
        "D": p.nth(p.downs, 0),
        "G": p.nth(p.drops, -1, at_least=2),
        "H": p.nth(p.outro, 0),
    }


def _drops_fill(p: _Points) -> list[NewCue]:
    return list(p.drops)


def _four_jobs(p: _Points) -> Slots:
    return {
        "A": p.nth(p.intro_end, 0) or p.nth(p.intro, 0),
        "B": p.nth(p.downs, 0),
        "C": p.drop_after_breakdown(),
        "H": p.nth(p.outro, 0),
    }


def _six_sections(p: _Points) -> Slots:
    return {
        "A": p.nth(p.intro, 0),
        "B": p.groove(),
        "C": p.nth(p.drops, 0),
        "D": p.nth(p.downs, 0),
        "E": p.nth(p.drops, -1, at_least=2),
        "F": p.nth(p.outro, 0),
    }


def _mix_template(p: _Points) -> Slots:
    return {
        "A": p.nth(p.intro, 0),
        "B": p.nth(p.intro_end, 0),
        "C": p.hook(),
        "D": p.nth(p.drops, 0),
        "E": p.nth(p.downs, 0),
        "F": p.nth(p.outro, 0),
    }


def _time_order(p: _Points) -> Slots:
    jumps = [pt for pt in p.all if role_of(pt.comment) in JUMP_ROLES]
    return dict(zip("ABCDEFGH", jumps, strict=False))


@dataclass(frozen=True)
class Pattern:
    name: str
    title: str
    description: str
    source: str
    rows: tuple[tuple[str, str], ...]  # (pad, what it holds), for the table
    slots: Callable[[_Points], Slots]
    #: Points for pads C to F that are still empty, in this order.
    fill: Callable[[_Points], list[NewCue]] | None = None


PATTERNS: dict[str, Pattern] = {
    p.name: p
    for p in (
        Pattern(
            "trackchat_bank",
            "TrackChat bank (fixed jobs, all eight pads)",
            "Intro, first drop, last breakdown and Outro always on the same pads; "
            "later drops in between; empty pads filled with other sections.",
            "The maintainer's layout (D-39).",
            (
                ("A", "Intro"),
                ("B", "First drop or chorus"),
                ("C", "First breakdown (two or more)"),
                ("D", "Second drop or chorus"),
                ("E", "Drop or chorus before the last (four or more)"),
                ("F", "Last drop or chorus (three or more)"),
                ("G", "Last breakdown"),
                ("H", "Outro"),
                ("C-F empty", "Other drops, then breakdowns, then builds"),
            ),
            _bank,
            _bank_fill,
        ),
        Pattern(
            "groove_bank",
            "Groove bank (intro, groove, first and last drop)",
            "Intro, groove, first drop and first breakdown early; last drop and Outro on "
            "G and H; E and F (and any empty pad from C) get the other drops and choruses.",
            "The maintainer's layout (FR-116).",
            (
                ("A", "Intro"),
                ("B", "Groove: first verse, else Intro end"),
                ("C", "First drop or chorus"),
                ("D", "First breakdown"),
                ("E-F", "Other drops or choruses, in song order"),
                ("G", "Last drop or chorus (two or more)"),
                ("H", "Outro"),
            ),
            _groove_bank,
            _drops_fill,
        ),
        Pattern(
            "four_jobs",
            "Four jobs (first and last pads)",
            "Four cues on the same pads for the same jobs; pads D to G stay free.",
            "Digital DJ Tips, 'How To Set Hot Cues (And 3 Easy Ways To Use Them)'.",
            (
                ("A", "Where the track gets going (Intro end, else Intro)"),
                ("B", "First breakdown"),
                ("C", "The drop after it"),
                ("H", "Outro: a safe place to mix out"),
            ),
            _four_jobs,
        ),
        Pattern(
            "six_sections",
            "Six sections in song order",
            "Intro, groove, first drop, breakdown, final drop, outro; G and H free.",
            "VirtualDJ, 'How to Set Cue Points for Cleaner DJ Mixes'.",
            (
                ("A", "Intro: first mixable beat"),
                ("B", "First verse, else Intro end (main groove)"),
                ("C", "First drop or chorus"),
                ("D", "First breakdown"),
                ("E", "Last drop or chorus (two or more)"),
                ("F", "Outro"),
            ),
            _six_sections,
        ),
        Pattern(
            "mix_template",
            "Mix-in / mix-out template",
            "First downbeat, mix-in phrase, hook, main drop, breakdown, mix-out; two pads "
            "left open for loops or stabs.",
            "Digital DJ Pool, 'Hot Cues for DJs: Where to Set Them and Why'.",
            (
                ("A", "Intro: first clean downbeat"),
                ("B", "Intro end: main mix-in phrase"),
                ("C", "First verse, else first build (hook)"),
                ("D", "First drop or chorus"),
                ("E", "First breakdown"),
                ("F", "Outro: start of the mix-out"),
            ),
            _mix_template,
        ),
        Pattern(
            "time_order",
            "Time order",
            "Every intro, build, drop, chorus, breakdown and outro start in time order "
            "from A, up to eight.",
            "TrackChat's first layout (D-36).",
            (("A-H", "Jump points in the order they play"),),
            _time_order,
        ),
    )
}


def get_pattern(name: str | None) -> Pattern | None:
    return PATTERNS.get(name or DEFAULT_PATTERN)


def layout(pattern: Pattern, points: Sequence[NewCue]) -> list[tuple[int, NewCue]]:
    """(Kind, point) for a track's points, by pad. A point is used once."""
    p = _Points(points)
    slots = pattern.slots(p)
    used: list[NewCue] = []
    pads: dict[str, NewCue] = {}
    for letter in "ABCDEFGH":
        pt = slots.get(letter)
        if pt is not None and pt not in used:
            pads[letter] = pt
            used.append(pt)
    if pattern.fill is not None:
        free = [letter for letter in "CDEF" if letter not in pads]
        rest = [pt for pt in pattern.fill(p) if pt not in used][: len(free)]
        rest.sort(key=lambda pt: pt.ms)
        pads.update(zip(free, rest, strict=False))
    return sorted(((PAD_KINDS[k], pt) for k, pt in pads.items()), key=lambda kp: kp[0])


def table(pattern: Pattern) -> str:
    lines = ["| Pad | Holds |", "| --- | --- |"]
    lines += [f"| {pad} | {what} |" for pad, what in pattern.rows]
    return "\n".join(lines)
