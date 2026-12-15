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

from trackchat.core.cue_schemes import role_of, split_name
from trackchat.core.hot_cue_patterns import JUMP_ROLES as HOT_ROLES
from trackchat.core.phrase_cues import HOT_CUE_COLOR
from trackchat.errors import ErrorCode, PluginError
from trackchat.runtime import Runtime
from trackchat.tools import safety
from trackchat.tools.phrase_cues import (
    get_phrases,
    list_cue_colour_schemes,
    plan_phrase_cues,
    plan_remove_cues,
)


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
        # Rekordbox's plain memory cue shape, or a coloured one (survey, "Cue colours").
        assert set(shapes) <= {(-1, None, None, -1, 1)} | {(c, 0, None, -1, 1) for c in range(8)}
        assert any(s[0] >= 0 for s in shapes)
    finally:
        con.close()

    again = plan_phrase_cues(rt, max_existing_cues=None)
    assert again.affected_count < plan.affected_count  # the new cues are seen


def test_bad_bars(rt: Runtime) -> None:
    with pytest.raises(PluginError) as e:
        plan_phrase_cues(rt, bars_left=[0])
    assert e.value.code is ErrorCode.INVALID_INPUT


def _cues(library_dir: Path, tid: str) -> list[tuple[int, int, str, int | None, int | None]]:
    con = sqlite3.connect(library_dir / "master.db")
    try:
        rows = con.execute(
            "SELECT Kind, InMsec, COALESCE(Comment, ''), Color, ColorTableIndex FROM djmdCue "
            "WHERE ContentID = ? ORDER BY InMsec, Kind",
            (tid,),
        ).fetchall()
        cc = con.execute(
            "SELECT Cues, rb_cue_count FROM contentCue WHERE ContentID = ?", (tid,)
        ).fetchone()
        assert cc is not None and cc[1] == len(rows) == len(json.loads(cc[0]))
        return rows
    finally:
        con.close()


def _phrased_track(rt: Runtime) -> str:
    idx = rt.library(rt.load_config()).index()
    for t in idx.tracks:
        p = get_phrases(rt, t.id, cue_type="hot")
        if len(p.would_add) >= 3 and not p.pads_taken:
            return t.id
    pytest.skip("no track with room for hot cues")


def test_hot_cues_on_fixed_pads_with_colours(rt: Runtime, library_dir: Path) -> None:
    tid = _phrased_track(rt)
    before = _cues(library_dir, tid)
    plan = plan_phrase_cues(rt, track_ids=[tid], max_existing_cues=None, cue_type="hot")
    assert plan.affected_count == 1
    safety.apply_plan(rt, plan.token)
    after = _cues(library_dir, tid)
    new_hot = [c for c in after if c[0] != 0 and c not in before]
    palette = set(HOT_CUE_COLOR.values())
    assert new_hot and all(c[3] == -1 and c[4] in palette for c in new_hot)
    assert len(new_hot) <= 8
    names = {c[2]: c[4] for c in new_hot}
    pads = {c[2]: c[0] for c in new_hot}
    assert all(role_of(n) in HOT_ROLES for n in pads)  # D-39: no plain Intro end/countdown
    if "Outro" in names:
        assert names["Outro"] == 56 and pads["Outro"] == 9  # purple, pad H
    if "Drop" in pads:
        assert pads["Drop"] == 2  # pad B
    if "Drop" in names:
        assert names["Drop"] == 42  # red in the default scheme
    again = plan_phrase_cues(rt, track_ids=[tid], max_existing_cues=None, cue_type="hot")
    assert again.affected_count == 0


def test_taken_pads_need_naming_the_track(rt: Runtime, library_dir: Path) -> None:
    idx = rt.library(rt.load_config()).index()
    tid = next((t.id for t in idx.tracks if get_phrases(rt, t.id, cue_type="hot").pads_taken), None)
    if tid is None:
        pytest.skip("no track with a taken pad")
    plan = plan_phrase_cues(rt, track_ids=[tid], max_existing_cues=None, cue_type="hot")
    assert {s.reason for s in plan.skipped if s.track_id == tid} == {"hot_cue_pads_taken"}
    assert any(tid in w for w in plan.warnings)
    replace = plan_phrase_cues(
        rt, track_ids=[tid], max_existing_cues=None, cue_type="hot", replace_hot_cues_on=[tid]
    )
    assert replace.affected_count == 1
    assert any("REMOVED" in w for w in replace.warnings)
    assert any(a.startswith("- hot cue") for a in replace.changes[0].after)
    safety.apply_plan(rt, replace.token)
    _cues(library_dir, tid)  # both stores still agree


def test_remove_cues_by_comment(rt: Runtime, library_dir: Path) -> None:
    tid = _phrased_track(rt)
    plan = plan_phrase_cues(rt, track_ids=[tid], max_existing_cues=None, cue_type="both")
    safety.apply_plan(rt, plan.token)
    with_phrase = _cues(library_dir, tid)
    assert any(c[2] == "Intro" for c in with_phrase)
    with pytest.raises(PluginError):
        plan_remove_cues(rt)  # no whole-library default
    gone = plan_remove_cues(rt, track_ids=[tid], cue_type="memory", comments=["intro"])
    assert gone.affected_count == 1
    safety.apply_plan(rt, gone.token)
    left = _cues(library_dir, tid)
    assert not any(c[0] == 0 and c[2] == "Intro" for c in left)
    assert any(c[0] != 0 and c[2] == "Intro" for c in left) or not any(
        c[0] != 0 and c[2] == "Intro" for c in with_phrase
    )


def test_remove_memory_cues_on_hot_cues(rt: Runtime, library_dir: Path) -> None:
    """FR-118: memory cues on a hot cue's spot go; the hot cues and others stay."""
    tid = _phrased_track(rt)
    plan = plan_phrase_cues(rt, track_ids=[tid], max_existing_cues=None, cue_type="both")
    safety.apply_plan(rt, plan.token)  # the default keeps memory cues on hot cues (D-32)
    before = _cues(library_dir, tid)
    hot = [c[1] for c in before if c[0] != 0]
    on_hot = [c for c in before if c[0] == 0 and any(abs(c[1] - h) < 500 for h in hot)]
    assert on_hot
    with pytest.raises(PluginError):
        plan_remove_cues(rt, track_ids=[tid], cue_type="hot", on_hot_cues=True)
    gone = plan_remove_cues(rt, track_ids=[tid], on_hot_cues=True)
    assert len(gone.changes[0].before) == len(on_hot)
    assert all(line.startswith("memory cue") for line in gone.changes[0].before)
    safety.apply_plan(rt, gone.token)
    after = _cues(library_dir, tid)
    assert len(after) == len(before) - len(on_hot)
    assert [c for c in after if c[0] != 0] == [c for c in before if c[0] != 0]


def test_sections_and_schemes(rt: Runtime, library_dir: Path) -> None:
    schemes = list_cue_colour_schemes(rt)
    assert schemes.current == "mix_zones" and len(schemes.schemes) >= 4
    assert all(s.table.startswith("| Point | Colour |") for s in schemes.schemes)
    with pytest.raises(PluginError):
        plan_phrase_cues(rt, colour_scheme="nope")
    tid = _phrased_track(rt)
    plain = get_phrases(rt, tid, cue_type="memory", sections=[])
    full = get_phrases(rt, tid, cue_type="memory", colour_scheme="energy")
    # A section on a mix point shares its name ("Drop / Intro end", D-40).
    names = {part for c in full.would_add for part in split_name(c.comment) if part}
    assert {c.comment for c in plain.would_add} <= names
    for c in full.would_add:
        if c.comment.startswith("Drop") and split_name(c.comment)[1] is None:
            assert c.colour == "red"
        if c.comment == "Intro":
            assert c.colour == "green"
    plan = plan_phrase_cues(rt, track_ids=[tid], max_existing_cues=None, cue_type="memory")
    safety.apply_plan(rt, plan.token)
    switch = plan_phrase_cues(
        rt,
        track_ids=[tid],
        max_existing_cues=None,
        cue_type="memory",
        colour_scheme="sections",
        recolour=True,
    )
    assert switch.affected_count == 1
    assert any(a.startswith("colour memory cue Intro blue") for a in switch.changes[0].after)
    safety.apply_plan(rt, switch.token)
    _cues(library_dir, tid)  # both stores still agree


def test_redo_hot_cues_is_a_no_op_on_the_new_layout(rt: Runtime) -> None:
    tid = _phrased_track(rt)
    plan = plan_phrase_cues(rt, track_ids=[tid], max_existing_cues=None, cue_type="hot")
    safety.apply_plan(rt, plan.token)
    again = plan_phrase_cues(
        rt, track_ids=[tid], max_existing_cues=None, cue_type="hot", redo_hot_cues=True
    )
    assert again.affected_count == 0  # the cues it laid out are already in place
    with pytest.raises(PluginError):
        plan_phrase_cues(rt, track_ids=[tid], redo_hot_cues=True)  # memory cues
