"""get_phrases and plan_phrase_cues on the fixture library (T38: FR-103, FR-104).

The fixture carries the sampled tracks' analysis files (spec §12.1).
Assertions are on structure and counts (FR-72).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from trackchat.errors import ErrorCode, PluginError
from trackchat.runtime import Runtime
from trackchat.tools import safety
from trackchat.tools.phrase_cues import get_phrases, plan_phrase_cues


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path, rekordbox_closed: None) -> Iterator[Runtime]:
    if not (library_dir / "share").is_dir():
        pytest.skip("fixture has no analysis files: run `make fixture`")
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text("writes_enabled = true\nbulk_threshold = 100000\n")
    runtime = Runtime(data, db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


def test_get_phrases(rt: Runtime) -> None:
    idx = rt.library(rt.load_config()).index()
    found = [get_phrases(rt, t.id) for t in idx.tracks[:40]]
    with_phrases = [f for f in found if f.phrases]
    assert with_phrases, "the fixture should have phrase analysis"
    for f in with_phrases:
        assert f.analysed and f.mood in {"high", "mid", "low"}
        assert f.phrases[0].name == "Intro"
        beats = [p.beat for p in f.phrases]
        assert beats == sorted(beats)
    with pytest.raises(PluginError) as e:
        get_phrases(rt, "nope")
    assert e.value.code is ErrorCode.NOT_FOUND


def test_plan_and_apply_keeps_both_cue_stores_in_step(rt: Runtime, library_dir: Path) -> None:
    plan = plan_phrase_cues(rt)
    assert plan.kind == "cues" and plan.affected_count > 0
    assert all(s.reason for s in plan.skipped)
    for c in plan.changes:
        assert c.after and all(" at " in a for a in c.after)
    result = safety.apply_plan(rt, plan.token, confirm_count=plan.affected_count)
    assert result.applied == plan.affected_count

    con = sqlite3.connect(library_dir / "master.db")
    try:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        for cid, cues, count in con.execute("SELECT ContentID, Cues, rb_cue_count FROM contentCue"):
            ids = [str(e["ID"]) for e in json.loads(cues)]
            rows = {
                str(r[0]) for r in con.execute("SELECT ID FROM djmdCue WHERE ContentID=?", (cid,))
            }
            assert set(ids) == rows and count == len(ids)
        shapes = con.execute(
            "SELECT DISTINCT Color, ColorTableIndex, ActiveLoop, OutMsec, InFrame = InMsec*150/1000"
            " FROM djmdCue WHERE Kind = 0"
        ).fetchall()
        assert shapes == [(-1, None, None, -1, 1)]  # Rekordbox's memory cue shape (survey)
    finally:
        con.close()

    again = plan_phrase_cues(rt, max_existing_cues=None)
    assert again.affected_count < plan.affected_count  # the new cues are seen


def test_bad_bars(rt: Runtime) -> None:
    with pytest.raises(PluginError) as e:
        plan_phrase_cues(rt, bars_left=[0])
    assert e.value.code is ErrorCode.INVALID_INPUT
