"""library/anlz.py (phrase and beat-grid reader) and core/phrase_cues.py (FR-103, FR-104)."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from trackchat.core.cue_schemes import SCHEMES, check_custom, colour_for, custom_key, role_of
from trackchat.core.cue_schemes import table as scheme_table
from trackchat.core.hot_cue_patterns import PATTERNS, layout, table
from trackchat.core.phrase_cues import (
    SECTIONS,
    NewCue,
    PhraseMark,
    assign_pads,
    frames,
    lead_ins,
    phrase_starts,
    plan_cues,
    section_points,
)
from trackchat.library import anlz

_MASK = bytes.fromhex("CBE1EEFAE5EEADEEE9D2E9EBE1E9F3E8E9F4E1")


def _file(*tags: bytes) -> bytes:
    body = b"".join(tags)
    return b"PMAI" + struct.pack(">II", 28, 28 + len(body)) + b"\0" * 16 + body


def _pqtz(beats: list[tuple[int, int, int]]) -> bytes:
    entries = b"".join(struct.pack(">HHI", *b) for b in beats)
    return (
        b"PQTZ"
        + struct.pack(">II", 24, 24 + len(entries))
        + b"\0" * 4
        + struct.pack(">II", 0x80000, len(beats))
        + entries
    )


def _pssi(mood: int, end_beat: int, phrases: list[tuple[int, int]], masked: bool = False) -> bytes:
    entries = b"".join(
        struct.pack(">HHH", i + 1, beat, kind) + b"\0" * 18
        for i, (beat, kind) in enumerate(phrases)
    )
    head = struct.pack(">IHH", 24, len(phrases), mood) + b"\0" * 6 + struct.pack(">H", end_beat)
    head += b"\0" * 4
    tag = bytearray(b"PSSI" + struct.pack(">II", 32, 32 + len(entries)) + head + entries)
    if masked:
        for x in range(len(tag) - 18):
            tag[18 + x] ^= (_MASK[x % len(_MASK)] + len(phrases)) & 0xFF
    return bytes(tag)


BEATS = [((i % 4) + 1, 12800, 50 + i * 469) for i in range(400)]
PHRASES = [(1, 1), (33, 1), (65, 2), (129, 5), (257, 3), (321, 5), (385, 6)]


@pytest.mark.parametrize("masked", [False, True])
def test_reads_grid_and_phrases(tmp_path: Path, masked: bool) -> None:
    dat = tmp_path / "ANLZ0000.DAT"
    dat.write_bytes(_file(_pqtz(BEATS)))
    dat.with_suffix(".EXT").write_bytes(
        _file(b"PWV3" + struct.pack(">II", 12, 16) + b"\0" * 4, _pssi(1, 400, PHRASES, masked))
    )
    a = anlz.read_analysis(dat)
    assert a is not None and a.structure is not None
    assert len(a.beats) == 400 and a.beats[1].ms == 519 and a.beats[0].bpm == 128.0
    assert a.structure.mood == "high" and a.structure.end_beat == 400
    assert [p.name for p in a.structure.phrases] == [
        "Intro",
        "Intro",
        "Up",
        "Chorus",
        "Down",
        "Chorus",
        "Outro",
    ]


def test_no_grid_or_no_phrases(tmp_path: Path) -> None:
    dat = tmp_path / "ANLZ0000.DAT"
    dat.write_bytes(_file())
    assert anlz.read_analysis(dat) is None
    dat.write_bytes(_file(_pqtz(BEATS)))
    a = anlz.read_analysis(dat)
    assert a is not None and a.structure is None
    with pytest.raises(anlz.AnlzError):
        anlz.tags(b"nope")


def test_mid_mood_names() -> None:
    s = anlz.structure(_pssi(2, 100, [(1, 1), (17, 2), (33, 8), (49, 9), (65, 10)]))
    assert [p.name for p in s.phrases] == ["Intro", "Verse 1", "Bridge", "Chorus", "Outro"]


MS = [50 + i * 469 for i in range(400)]
MARKS = [PhraseMark(b, n) for b, n in [(1, "Intro"), (33, "Intro"), (65, "Up"), (385, "Outro")]]


def test_plan_cues_points() -> None:
    got = plan_cues(MS, MARKS, 400)
    assert [(c.beat, c.comment) for c in got] == [
        (1, "Intro"),
        (65, "Build"),  # the Intro end, named for the Up phrase that starts there (D-41)
        (272, "32 bars left"),
        (336, "16 bars left"),
        (385, "Outro"),
    ]
    assert got[0].ms == 50


def test_plan_cues_skips_near_existing_memory_cues_and_options() -> None:
    near_intro = MS[1]  # one beat after the intro
    got = plan_cues(MS, MARKS, 400, [near_intro], bars_left=[8], intro_end=False)
    assert [c.comment for c in got] == ["8 bars left", "Outro"]  # no Intro, no Intro end
    # 16 bars left falls on the Outro: kept once.
    same = plan_cues(MS, [*MARKS[:3], PhraseMark(337, "Outro")], 401, bars_left=[16])
    assert [c.comment for c in same] == ["Intro", "Build", "Outro"]
    assert plan_cues([], MARKS, 400) == [] and plan_cues(MS, [], 400) == []


def test_frames_match_rekordbox() -> None:
    # Values from memory cues Rekordbox wrote (survey, "Cues").
    assert [frames(ms) for ms in (264206, 806, 122774)] == [39630, 120, 18416]


def test_colour_scheme() -> None:
    assert all(c.colour is None for c in plan_cues(MS, MARKS, 400))
    mix = SCHEMES["mix_zones"]
    got = {c.comment: c.colour for c in plan_cues(MS, MARKS, 400, scheme=mix)}
    assert got == {
        "Intro": "green",
        "Build": "yellow",
        "32 bars left": "orange",
        "16 bars left": "pink",
        "Outro": "purple",
    }
    assert colour_for("64 bars left", [64, 32, 16], mix) == "yellow"
    assert colour_for("4 bars left", [32, 16], mix) == "pink"  # nearer than any given
    assert colour_for("Solo", [32, 16], mix) is None
    assert colour_for("Drop 3", [32, 16], SCHEMES["energy"]) == "red"


def test_every_scheme_is_complete() -> None:
    for s in SCHEMES.values():
        rows = s.rows([32, 16])
        assert [p for p, _ in rows][-2:] == ["32 bars left", "16 bars left"]
        assert all(
            c in ("pink", "red", "orange", "yellow", "green", "aqua", "blue", "purple")
            for _, c in rows
        )
        assert scheme_table(s, [32, 16]).count("\n") == len(rows) + 1
    assert role_of("Breakdown 2") == "Breakdown" and role_of("Drops") is None


EDM = [
    PhraseMark(b, n)
    for b, n in [
        (1, "Intro"),
        (33, "Up"),
        (65, "Chorus"),
        (97, "Chorus"),
        (129, "Down"),
        (161, "Up"),
        (193, "Chorus"),
        (257, "Outro"),
    ]
]


def test_section_points() -> None:
    all_sections = ["build", "drop", "breakdown", "chorus"]
    assert section_points(EDM, "high", all_sections) == [
        (33, "Build"),
        (65, "Drop"),  # one run of Chorus phrases is one drop
        (129, "Breakdown"),
        (161, "Build 2"),
        (193, "Drop 2"),
    ]
    assert section_points(EDM, "mid", ["chorus"]) == [(65, "Chorus"), (193, "Chorus 2")]
    assert section_points(EDM, "high", ["chorus"]) == []
    got = plan_cues(MS, EDM, 300, mood="high", sections=["drop"], bars_left=[])
    assert [c.comment for c in got] == ["Intro", "Build", "Drop", "Drop 2", "Outro"]


def _pts(*names: str) -> list[NewCue]:
    return [NewCue(i * 1000, i * 4 + 1, n) for i, n in enumerate(names)]


def _bank(points: list[NewCue], pattern: str = "trackchat_bank") -> dict[str, str]:
    letters = dict(zip((1, 2, 3, 5, 6, 7, 8, 9), "ABCDEFGH", strict=True))
    return {letters[k]: p.comment for k, p in layout(PATTERNS[pattern], points)}


def test_layout_fixed_pads() -> None:
    """D-39: A Intro, B first drop, G last breakdown, H Outro, whatever else there is."""
    full = _pts(
        "Intro",
        "Intro end",
        "Build",
        "Drop",
        "Breakdown",
        "Build 2",
        "Drop 2",
        "Breakdown 2",
        "Drop 3",
        "Drop 4",
        "Drop 5",
        "32 bars left",
        "16 bars left",
        "Outro",
    )
    assert _bank(full) == {
        "A": "Intro",
        "B": "Drop",
        "C": "Breakdown",  # the first of two
        "D": "Drop 2",
        "E": "Drop 4",  # the one before the last
        "F": "Drop 5",  # the last
        "G": "Breakdown 2",  # the last
        "H": "Outro",
    }  # never the Intro end or the countdown; Drop 3 and the builds don't fit


def test_layout_fills_empty_pads() -> None:
    simple = _pts("Intro", "Build", "Drop", "Breakdown", "Build 2", "Drop 2", "Outro")
    assert _bank(simple) == {
        "A": "Intro",
        "B": "Drop",
        "C": "Build",  # empty pads C, E, F: the builds, in time order
        "D": "Drop 2",
        "E": "Build 2",
        "G": "Breakdown",
        "H": "Outro",
    }
    three = _pts("Intro", "Chorus", "Chorus 2", "Chorus 3", "Outro")
    assert _bank(three) == {
        "A": "Intro",
        "B": "Chorus",
        "D": "Chorus 2",
        "F": "Chorus 3",
        "H": "Outro",
    }
    assert _bank(_pts("Intro", "Outro")) == {"A": "Intro", "H": "Outro"}


def test_assign_pads_cover_and_conflicts() -> None:
    pts = [NewCue(MS[b - 1], b, n) for b, n in [(1, "Intro"), (65, "Drop"), (272, "Outro")]]
    layout_ = layout(PATTERNS["trackchat_bank"], pts)
    assert [k for k, _ in layout_] == [1, 2, 9]
    # Hot cue A sits on the intro: it covers it; B is free; H is taken by another cue.
    got = assign_pads(MS, layout_, [("a", 1, MS[0]), ("h", 9, MS[150])])
    assert [(k, c.comment) for k, c in got.add] == [(2, "Drop")]
    assert [(k, c.comment, old) for k, c, old in got.conflicts] == [(9, "Outro", "h")]


def test_cues_are_named_for_the_phrase_that_starts_there() -> None:
    """D-41: the intro ends where the drop starts, and the last breakdown is 32 bars
    out: those cues are named Drop and Breakdown; the bar points go in `also`."""
    marks = [
        PhraseMark(1, "Intro"),
        PhraseMark(33, "Chorus"),
        PhraseMark(97, "Down"),
        PhraseMark(129, "Chorus"),
        PhraseMark(193, "Outro"),
    ]
    end = 97 + 32 * 4  # 32 bars left falls on the Down at 97
    scheme = SCHEMES["mix_zones"]
    got = plan_cues(
        MS,
        marks,
        end,
        mood="high",
        sections=["drop", "breakdown"],
        scheme=scheme,
        bars_left=[32, 4],
    )
    by_name = {c.comment: c for c in got}
    assert list(by_name) == ["Intro", "Drop", "Breakdown", "Drop 2", "Outro", "4 bars left"]
    assert by_name["Drop"].also == ("Intro end",) and by_name["Drop"].colour == "red"
    assert by_name["Breakdown"].also == ("32 bars left",)
    assert by_name["4 bars left"].also == () and by_name["4 bars left"].colour == "pink"
    # Not asked for, a section still names a bar point that lands on it.
    only_mix = plan_cues(MS, marks, end, mood="high", bars_left=[32])
    assert [c.comment for c in only_mix] == ["Intro", "Drop", "Breakdown", "Outro"]
    assert role_of("Drop 2 / 16 bars left") == "Drop"  # names from the old rule still read


def test_every_phrase_change_and_vocal_sections() -> None:
    marks = [
        PhraseMark(1, "Intro"),
        PhraseMark(33, "Verse 1"),
        PhraseMark(49, "Verse 1"),
        PhraseMark(65, "Chorus"),
        PhraseMark(97, "Verse 2"),
        PhraseMark(129, "Bridge"),
        PhraseMark(161, "Chorus"),
        PhraseMark(225, "Outro"),
    ]
    got = plan_cues(MS, marks, 300, mood="mid", sections=SECTIONS, bars_left=[])
    assert [c.comment for c in got] == [
        "Intro",
        "Verse",
        "Chorus",
        "Verse 2",
        "Bridge",
        "Chorus 2",
        "Outro",
    ]  # one per run; Verse 1 and Verse 2 are different phrases


def test_patterns_from_guides() -> None:
    pts = _pts("Intro", "Build", "Drop", "Breakdown", "Build 2", "Drop 2", "Outro")
    ie = NewCue(pts[1].ms, pts[1].beat, "Build", None, ("Intro end",))
    pts[1] = ie
    assert _bank(pts, "four_jobs") == {"A": "Build", "B": "Breakdown", "C": "Drop 2", "H": "Outro"}
    assert _bank(pts, "six_sections") == {
        "A": "Intro",
        "B": "Build",
        "C": "Drop",
        "D": "Breakdown",
        "E": "Drop 2",
        "F": "Outro",
    }
    # The hook is the first build here, already on B: C stays empty, D keeps its job.
    assert _bank(pts, "mix_template") == {
        "A": "Intro",
        "B": "Build",
        "D": "Drop",
        "E": "Breakdown",
        "F": "Outro",
    }
    assert _bank(pts, "groove_bank") == {
        "A": "Intro",
        "B": "Build",  # no verse: the Intro end is the groove
        "C": "Drop",
        "D": "Breakdown",
        "G": "Drop 2",
        "H": "Outro",
    }
    many = _pts("Intro", "Verse", "Drop", "Breakdown", "Drop 2", "Drop 3", "Drop 4", "Outro")
    assert _bank(many, "groove_bank") == {
        "A": "Intro",
        "B": "Verse",
        "C": "Drop",
        "D": "Breakdown",
        "E": "Drop 2",  # the free pads get the other drops, in song order
        "F": "Drop 3",
        "G": "Drop 4",
        "H": "Outro",
    }
    no_down = _bank(_pts("Intro", "Drop", "Drop 2", "Drop 3", "Outro"), "groove_bank")
    assert no_down == {"A": "Intro", "C": "Drop", "D": "Drop 2", "G": "Drop 3", "H": "Outro"}
    order = _bank(pts, "time_order")
    assert list(order.values()) == [p.comment for p in pts]
    for pattern in PATTERNS.values():
        assert table(pattern).startswith("| Pad | Holds |")


def test_lead_ins_before_hot_cue_points() -> None:
    """D-42: memory cues 32 and 16 bars before each hot cue point, unless marked."""
    marks = [
        PhraseMark(1, "Intro"),
        PhraseMark(129, "Chorus"),
        PhraseMark(193, "Down"),
        PhraseMark(257, "Chorus"),
        PhraseMark(321, "Outro"),
    ]
    starts = phrase_starts(marks, "high")
    assert starts == {1: "Intro", 129: "Drop", 193: "Breakdown", 257: "Drop 2", 321: "Outro"}
    targets = [NewCue(MS[b - 1], b, n) for b, n in starts.items()]
    near = MS[129 - 64 - 1 + 1]  # one beat after 16 bars before the drop: already marked
    got = lead_ins(MS, targets, [32, 16], [near], starts, SCHEMES["mix_zones"])
    names = {c.comment: (c.beat, c.colour, c.also) for c in got}
    # Phrases here are 16 bars long, so most lead-ins land on a phrase start and
    # are named for it (D-41); 65 is marked by a cue already, so nothing goes there.
    assert names == {
        "Intro": (1, "green", ("32 bars before Drop",)),
        "Drop": (129, "red", ("16 bars before Breakdown",)),
        "Breakdown": (193, "blue", ("16 bars before Drop 2",)),
        "Drop 2": (257, "red", ("16 bars before Outro",)),
    }
    # Off the phrase grid, a lead-in keeps its bar name and the countdown colour.
    odd = [NewCue(MS[300], 301, "Drop 3")]
    got = lead_ins(MS, odd, [32, 16], [], starts, SCHEMES["mix_zones"])
    assert [(c.comment, c.colour) for c in got] == [
        ("32 bars before Drop 3", "orange"),
        ("16 bars before Drop 3", "pink"),
    ]
    assert lead_ins(MS, targets, [], [], starts) == []


def test_custom_colours_over_a_scheme() -> None:
    """FR-119: one map for memory and hot cues; counts apart from lead-ins."""
    assert custom_key(" drop ") == "Drop" and custom_key("8 Bar Left") == "8 bars left"
    assert custom_key("16 bars before") == "16 bars before" and custom_key("Solo") is None
    with pytest.raises(ValueError):
        check_custom({"Build": "teal"})
    mix = SCHEMES["mix_zones"]
    assert mix.with_custom({}) is mix
    mine = mix.with_custom(check_custom({"build": "orange", "16 bars before": "yellow"}))
    for hot in (False, True):
        assert colour_for("Build 2", [32, 16], mine, hot=hot) == "orange"
    assert colour_for("16 bars before Drop", [32, 16], mine) == "yellow"
    assert colour_for("16 bars left", [32, 16], mine) == "pink"  # not split before
    assert colour_for("16 bars left", [32, 16], mix) == colour_for(
        "16 bars before Drop", [32, 16], mix
    )
    eight = mix.with_custom({"8 bars left": "aqua"})
    assert [colour_for(f"{n} bars left", [32, 16, 8], eight) for n in (32, 16, 8)] == [
        "yellow",
        "orange",
        "aqua",
    ]
    assert ("16 bars before", "yellow") in mine.rows([32, 16], [16])
