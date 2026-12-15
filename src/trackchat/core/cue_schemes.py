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

The user's own colours (`[cues] custom_colours`, FR-119, D-45) go over the
chosen scheme: a colour per point name, per "N bars left" point and per
"N bars before" lead-in, the same for memory and hot cues.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

COLOURS = ("pink", "red", "orange", "yellow", "green", "aqua", "blue", "purple")
#: The scheme used when the user hasn't picked one (D-36's colours).
DEFAULT_SCHEME = "mix_zones"
#: Point names in the order a scheme's table lists them.
ROLES = (
    "Intro",
    "Intro end",
    "Verse",
    "Build",
    "Drop",
    "Breakdown",
    "Chorus",
    "Bridge",
    "Outro",
)
#: Section roles; repeats are numbered ("Drop 2").
SECTION_ROLES = ("Verse", "Build", "Drop", "Breakdown", "Chorus", "Bridge")


@dataclass(frozen=True)
class Scheme:
    name: str
    title: str
    description: str
    source: str
    colours: dict[str, str]  # point name (ROLES) -> colour
    countdown: tuple[str, str, str]  # nearest the end, the next, earlier ones
    #: "16 bars left" or "16 bars before" -> colour, over the countdown (FR-119).
    counts: dict[str, str] = field(default_factory=dict)
    custom: dict[str, str] = field(default_factory=dict)  # the user's colours

    def rows(self, bars_left: Sequence[int], lead_in: Sequence[int] = ()) -> list[tuple[str, str]]:
        """(point, colour) in track order, with the countdown for `bars_left` and
        the lead-ins for `lead_in`. The point names are custom_colours keys."""
        out = [(r, self.colours[r]) for r in ROLES if r != "Outro"]
        out.append(("Outro", self.colours["Outro"]))
        for bars in sorted(set(bars_left), reverse=True):
            out.append((bars_left_name(bars), self.left_colour(bars, bars_left)))
        for bars in sorted(set(lead_in), reverse=True):
            out.append((f"{bars} bars before", self.before_colour(bars, lead_in)))
        return out

    def countdown_colour(self, bars: int, bars_left: Sequence[int]) -> str:
        order = sorted(set(bars_left) | {bars})  # nearest the end first
        return self.countdown[min(order.index(bars), 2)]

    def left_colour(self, bars: int, bars_left: Sequence[int]) -> str:
        return self.counts.get(bars_left_name(bars)) or self.countdown_colour(bars, bars_left)

    def before_colour(self, bars: int, lead_in: Sequence[int]) -> str:
        return self.counts.get(f"{bars} bars before") or self.countdown_colour(bars, lead_in)

    def with_custom(self, custom: Mapping[str, str]) -> Scheme:
        """This scheme with the user's colours over it (`check_custom`'d)."""
        if not custom:
            return self
        return dataclasses.replace(
            self,
            title=f"{self.title}, with your colours",
            colours={**self.colours, **{k: v for k, v in custom.items() if k in ROLES}},
            counts={**self.counts, **{k: v for k, v in custom.items() if k not in ROLES}},
            custom=dict(custom),
        )


_COUNT = re.compile(r"^\s*(\d+)\s+bars?\s+(left|before)\s*$", re.IGNORECASE)


def custom_key(key: str) -> str | None:
    """A custom_colours key in its own spelling: a point name ("Build"),
    "16 bars left" or "16 bars before"; None if it is none of those."""
    by_case = {r.casefold(): r for r in ROLES}
    if key.strip().casefold() in by_case:
        return by_case[key.strip().casefold()]
    m = _COUNT.match(key)
    if m and 1 <= int(m.group(1)) <= 128:
        return f"{int(m.group(1))} bars {m.group(2).lower()}"
    return None


def check_custom(custom: Mapping[str, str]) -> dict[str, str]:
    """custom_colours in canonical spelling. ValueError names a bad key or colour."""
    out: dict[str, str] = {}
    for key, colour in custom.items():
        canon = custom_key(key)
        if canon is None:
            raise ValueError(
                f"no cue point {key!r}; the points are {', '.join(ROLES)}, "
                "'N bars left' and 'N bars before' (N 1 to 128)"
            )
        if colour.strip().lower() not in COLOURS:
            raise ValueError(f"no colour {colour!r}; the colours are {', '.join(COLOURS)}")
        out[canon] = colour.strip().lower()
    return out


SCHEMES: dict[str, Scheme] = {
    s.name: s
    for s in (
        Scheme(
            "mix_zones",
            "Mix zones (TrackChat default)",
            "Cool where you mix in, warm counting down to the mix-out; drops red, "
            "breakdowns blue, 16 bars to go pink.",
            "The maintainer's scheme (D-36, D-44).",
            {
                "Intro": "green",
                "Intro end": "aqua",
                "Verse": "yellow",
                "Build": "yellow",
                "Drop": "red",
                "Breakdown": "blue",
                "Chorus": "red",
                "Bridge": "blue",
                "Outro": "purple",
            },
            ("pink", "orange", "yellow"),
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
                "Verse": "yellow",
                "Build": "orange",
                "Drop": "red",
                "Breakdown": "purple",
                "Chorus": "yellow",
                "Bridge": "purple",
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
                "Verse": "yellow",
                "Build": "orange",
                "Drop": "red",
                "Breakdown": "purple",
                "Chorus": "yellow",
                "Bridge": "purple",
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
                "Verse": "pink",
                "Build": "orange",
                "Drop": "red",
                "Breakdown": "green",
                "Chorus": "pink",
                "Bridge": "green",
                "Outro": "aqua",
            },
            ("blue", "purple", "purple"),
        ),
    )
}


#: Joins a section and the mix point on the same beat: "Drop / Intro end" (D-40).
SEP = " / "


def split_name(comment: str) -> tuple[str, str | None]:
    """(section or point, the mix point sharing its beat or None)."""
    first, sep, second = comment.partition(SEP)
    return (first, second) if sep else (comment, None)


def bars_left_name(bars: int) -> str:
    return f"{bars} bars left"


#: Lead-in memory cues before each hot cue, in bars (FR-115, D-42).
DEFAULT_LEAD_IN = (32, 16)


def bars_before_name(bars: int, target: str) -> str:
    """A lead-in cue's name: "32 bars before Drop 2"."""
    return f"{bars} bars before {target}"


def parse_bars_before(comment: str) -> tuple[int, str] | None:
    head, sep, target = comment.partition(" bars before ")
    return (int(head), target) if sep and head.isdigit() and target else None


def parse_bars_left(comment: str) -> int | None:
    """N for "N bars left", alone or as the mix point of a shared name."""
    first, second = split_name(comment)
    head, _, tail = (second or first).partition(" ")
    return int(head) if tail == "bars left" and head.isdigit() else None


def role_of(comment: str) -> str | None:
    """The scheme role of a TrackChat point name: "Drop 2" and "Drop / Intro end"
    are Drops."""
    comment = split_name(comment)[0]
    if comment in ROLES:
        return comment
    head, _, tail = comment.rpartition(" ")
    if head in SECTION_ROLES and tail.isdigit():
        return head
    return None


def get_scheme(name: str | None) -> Scheme | None:
    return SCHEMES.get(name or DEFAULT_SCHEME)


def colour_for(
    comment: str,
    bars_left: Sequence[int],
    scheme: Scheme,
    *,
    hot: bool = False,
    lead_in: Sequence[int] = DEFAULT_LEAD_IN,
) -> str | None:
    """The scheme's colour for a point name, or None for a name it doesn't know.
    A shared name takes its section's colour on a hot cue and its mix point's
    on a memory cue (D-40)."""
    first, second = split_name(comment)
    if second is not None:
        return colour_for(first if hot else second, bars_left, scheme)
    before = parse_bars_before(comment)
    if before is not None:  # a lead-in counts down to its hot cue like the end
        return scheme.before_colour(before[0], lead_in)
    role = role_of(comment)
    if role is not None:
        return scheme.colours[role]
    bars = parse_bars_left(comment)
    if bars is not None:
        return scheme.left_colour(bars, bars_left)
    return None


def table(scheme: Scheme, bars_left: Sequence[int], lead_in: Sequence[int] = ()) -> str:
    """A Markdown table of the scheme, for the user to choose from."""
    lines = ["| Point | Colour |", "| --- | --- |"]
    lines += [f"| {point} | {colour} |" for point, colour in scheme.rows(bars_left, lead_in)]
    return "\n".join(lines)
