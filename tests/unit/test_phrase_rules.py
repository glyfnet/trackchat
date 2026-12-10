"""library/anlz.py (phrase and beat-grid reader) and core/phrase_cues.py (FR-103, FR-104)."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from trackchat.core.phrase_cues import PhraseMark, frames, plan_cues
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
        (65, "Intro end"),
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
    assert [c.comment for c in same] == ["Intro", "Intro end", "Outro"]
    assert plan_cues([], MARKS, 400) == [] and plan_cues(MS, [], 400) == []


def test_frames_match_rekordbox() -> None:
    # Values from memory cues Rekordbox wrote (survey, "Cues").
    assert [frames(ms) for ms in (264206, 806, 122774)] == [39630, 120, 18416]
