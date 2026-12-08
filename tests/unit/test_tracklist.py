"""core/tracklist.py: parsing and fuzzy matching (FR-82)."""

from __future__ import annotations

import pytest

from trackchat.core.track import IndexedTrack
from trackchat.core.tracklist import Matcher, parse, parse_line


@pytest.mark.parametrize(
    ("line", "artist", "title"),
    [
        ("Artist - Title", "Artist", "Title"),
        ("01. Artist - Title [Some Label]", "Artist", "Title"),
        ("1) Artist \u2013 Title (Dub Mix)", "Artist", "Title (Dub Mix)"),
        ("12:34 Artist \u2014 Title", "Artist", "Title"),
        ("[1:02:03] A & B - Song", "A & B", "Song"),
        ("#4 Jay-Z - Song", "Jay-Z", "Song"),  # a hyphen inside a name is not a separator
        ("Song Name by Some Artist", "Some Artist", "Song Name"),
        ("Just a title", "", "Just a title"),
    ],
)
def test_parse_line(line: str, artist: str, title: str) -> None:
    p = parse_line(line)
    assert p is not None and (p.artist, p.title) == (artist, title)


def test_parse_skips_blank_lines_and_numbers_the_rest() -> None:
    got = parse("A - B\n\n  \nC - D\n")
    assert [(p.line_no, p.artist) for p in got] == [(1, "A"), (2, "C")]


LIB = [
    IndexedTrack(id="1", artist="Bicep", title="Glue (Original Mix)"),
    IndexedTrack(id="2", artist="Ross From Friends", title="Talk To Me You'll Understand"),
    IndexedTrack(id="3", artist="Floating Points, Four Tet", title="Anasickmodular"),
    IndexedTrack(id="4", artist="Someone Else", title="Glue Factory"),
    IndexedTrack(id="5", artist="Mall Grab", title="Pool Party", remixer="Other DJ"),
]


def status(line: str) -> tuple[str, str | None]:
    p = parse_line(line)
    assert p is not None
    r = Matcher(LIB).match(p)
    return r.status, (r.matches[0].track.id if r.matches else None)


def test_exact_and_version_tags_are_owned() -> None:
    assert status("Bicep - Glue") == ("owned", "1")
    assert status("bicep \u2013 glue (extended mix)") == ("owned", "1")


def test_artist_order_and_case_and_accents() -> None:
    assert status("Four Tet & Floating Points - Anasickmodular") == ("owned", "3")
    assert status("ROSS FROM FRIENDS - Talk to me youll understand") == ("owned", "2")


def test_title_only_line() -> None:
    assert status("Anasickmodular") == ("owned", "3")


def test_typo_is_maybe_or_owned_but_wrong_artist_is_not_owned() -> None:
    assert status("Bicep - Glu")[1] == "1"
    assert status("Nobody - Glue")[0] != "owned"


def test_missing() -> None:
    assert status("Totally Unknown - Nonexistent Track") == ("missing", None)
