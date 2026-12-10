"""Cue colour schemes (spec §9.18, FR-107, D-37). Pure.

DJs colour cues by what they mark, but there is no single standard: guides
and forums each publish their own. TrackChat offers a few well-known ones
as named schemes; the user picks one from a table (`list_cue_colour_schemes`)
and every cue TrackChat adds is coloured by it, memory and hot cues alike.

A scheme gives a colour to each kind of point: the mix points (Intro, Intro
end, Outro, N bars left) and the sections (Build, Drop, Breakdown, Chorus).
For the countdown it gives three colours: the nearest to the end, the next,
and any earlier ones. Colours are the eight Rekordbox shares between memory
and hot cues (pink, red, orange, yellow, green, aqua, blue, purple).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

COLOURS = ("pink", "red", "orange", "yellow", "green", "aqua", "blue", "purple")
#: The scheme used when the user hasn't picked one (D-36's colours).
DEFAULT_SCHEME = "mix_zones"
#: Point names in the order a scheme's table lists them.
ROLES = ("Intro", "Intro end", "Build", "Drop", "Breakdown", "Chorus", "Outro")


@dataclass(frozen=True)
class Scheme:
    name: str
    title: str
    description: str
    source: str
    colours: dict[str, str]  # point name (ROLES) -> colour
    countdown: tuple[str, str, str]  # nearest the end, the next, earlier ones

    def rows(self, bars_left: Sequence[int]) -> list[tuple[str, str]]:
        """(point, colour) in track order, with the countdown for `bars_left`."""
        out = [(r, self.colours[r]) for r in ROLES if r != "Outro"]
        out.append(("Outro", self.colours["Outro"]))
        for bars in sorted(set(bars_left), reverse=True):
            out.append((bars_left_name(bars), self.countdown_colour(bars, bars_left)))
        return out

    def countdown_colour(self, bars: int, bars_left: Sequence[int]) -> str:
        order = sorted(set(bars_left) | {bars})  # nearest the end first
        return self.countdown[min(order.index(bars), 2)]


SCHEMES: dict[str, Scheme] = {
    s.name: s
    for s in (
        Scheme(
            "mix_zones",
            "Mix zones (TrackChat default)",
            "Cool where you mix in, warm counting down to the mix-out; drops pink, "
            "breakdowns blue.",
            "The maintainer's scheme (D-36).",
            {
                "Intro": "green",
                "Intro end": "aqua",
                "Build": "yellow",
                "Drop": "pink",
                "Breakdown": "blue",
                "Chorus": "pink",
                "Outro": "purple",
            },
            ("red", "orange", "yellow"),
        ),
        Scheme(
            "energy",
            "Energy (red drop)",
            "Colour follows energy: green safe start, blue mix zones, orange build-ups and "
            "warnings, red drops, purple breakdowns, yellow vocals.",
            "Digital DJ Pool, 'Hot Cues for DJs: Where to Set Them and Why'.",
            {
                "Intro": "green",
                "Intro end": "blue",
                "Build": "orange",
                "Drop": "red",
                "Breakdown": "purple",
                "Chorus": "yellow",
                "Outro": "blue",
            },
            ("orange", "orange", "orange"),
        ),
        Scheme(
            "sections",
            "Song sections (blue in, green out)",
            "One colour per section: blue intro, red drop, purple breakdown, green outro.",
            "Cursa, 'DJ Mixing Foundations: Cueing, Hot Cues, and Loop Control'.",
            {
                "Intro": "blue",
                "Intro end": "aqua",
                "Build": "orange",
                "Drop": "red",
                "Breakdown": "purple",
                "Chorus": "yellow",
                "Outro": "green",
            },
            ("pink", "pink", "pink"),
        ),
        Scheme(
            "club",
            "Club (yellow in, red drop, green breakdown)",
            "A working DJ's set-up: yellow intro, orange build-up, red drops, green "
            "breakdowns, light blue outro.",
            "An Engine DJ community thread, 'How do you use Hot cues and loops?'.",
            {
                "Intro": "yellow",
                "Intro end": "yellow",
                "Build": "orange",
                "Drop": "red",
                "Breakdown": "green",
                "Chorus": "pink",
                "Outro": "aqua",
            },
            ("blue", "purple", "purple"),
        ),
    )
}


def bars_left_name(bars: int) -> str:
    return f"{bars} bars left"


def parse_bars_left(comment: str) -> int | None:
    head, _, tail = comment.partition(" ")
    return int(head) if tail == "bars left" and head.isdigit() else None


def role_of(comment: str) -> str | None:
    """The scheme role of a TrackChat point name: "Drop 2" is a Drop."""
    if comment in ROLES:
        return comment
    head, _, tail = comment.rpartition(" ")
    if head in ("Build", "Drop", "Breakdown", "Chorus") and tail.isdigit():
        return head
    return None


def get_scheme(name: str | None) -> Scheme | None:
    return SCHEMES.get(name or DEFAULT_SCHEME)


def colour_for(comment: str, bars_left: Sequence[int], scheme: Scheme) -> str | None:
    """The scheme's colour for a point name, or None for a name it doesn't know."""
    role = role_of(comment)
    if role is not None:
        return scheme.colours[role]
    bars = parse_bars_left(comment)
    if bars is not None:
        return scheme.countdown_colour(bars, bars_left)
    return None


def table(scheme: Scheme, bars_left: Sequence[int]) -> str:
    """A Markdown table of the scheme, for the user to choose from."""
    lines = ["| Point | Colour |", "| --- | --- |"]
    lines += [f"| {point} | {colour} |" for point, colour in scheme.rows(bars_left)]
    return "\n".join(lines)
