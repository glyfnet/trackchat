"""plan_my_tags through apply_plan against the fixture (T15: FR-23, survey "My Tags")."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pyrekordbox import Rekordbox6Database
from pyrekordbox.db6.registry import RekordboxAgentRegistry

from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library.index import LibraryIndex
from claude_rekordbox.models.query import TrackQuery
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.tools import safety
from claude_rekordbox.tools.my_tags import plan_my_tags

UUID4 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path, rekordbox_closed: None) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text("writes_enabled = true\nbulk_threshold = 1000\n")
    runtime = Runtime(data, db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


def index(rt: Runtime) -> LibraryIndex:
    return rt.library(rt.load_config()).index()


def rows(library_dir: Path, sql: str, *args: object) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        return list(conn.execute(sql, args))
    finally:
        conn.close()


def a_tag(idx: LibraryIndex) -> str:
    """A tag some, but not all, live tracks carry."""
    used = sorted({n for t in idx.tracks for n in t.my_tags})
    if not used:
        pytest.skip("no My Tags on live tracks in the fixture")
    return used[0]


def test_add_and_remove(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    tag = a_tag(idx)
    without = [t.id for t in idx.tracks if tag not in t.my_tags][:3]
    p = plan_my_tags(rt, add=[tag], track_ids=without)
    assert p.kind == "my_tags" and p.affected_count == len(without)
    assert all(tag in c.after and tag not in c.before for c in p.changes)
    assert RekordboxAgentRegistry.__update_sequence__ == []
    safety.apply_plan(rt, p.token)
    after = index(rt)
    assert all(tag in after.by_id[t].my_tags for t in without)
    new_rows = rows(
        library_dir,
        "SELECT smt.ID, smt.UUID, smt.TrackNo, smt.rb_local_usn FROM djmdSongMyTag smt "
        "JOIN djmdMyTag mt ON mt.ID = smt.MyTagID WHERE mt.Name = ? AND smt.ContentID = ?",
        tag,
        without[0],
    )
    assert len(new_rows) == 1
    rid, uuid, track_no, usn = new_rows[0]
    assert UUID4.match(rid) and UUID4.match(uuid) and rid != uuid  # survey, Q-03
    assert track_no is None and usn is not None

    again = plan_my_tags(rt, add=[tag], track_ids=without)
    assert again.affected_count == 0 and {s.reason for s in again.skipped} == {"no_change"}
    drop = plan_my_tags(rt, remove=[tag], track_ids=without[:1])
    safety.apply_plan(rt, drop.token)
    assert tag not in index(rt).by_id[without[0]].my_tags
    assert tag in index(rt).by_id[without[1]].my_tags


def test_create_in_new_section(
    rt: Runtime, library_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    idx = index(rt)
    target = [t.id for t in idx.tracks[:2]]
    p = plan_my_tags(rt, add=["Plugin Tag"], track_ids=target, create_missing_in="Plugin Section")
    assert any("New section" in w for w in p.warnings)
    commits: list[int] = []
    real = Rekordbox6Database.commit

    def counting(self: Rekordbox6Database, *a: Any, **k: Any) -> None:
        commits.append(1)
        real(self, *a, **k)

    monkeypatch.setattr(Rekordbox6Database, "commit", counting)
    safety.apply_plan(rt, p.token)
    assert commits == [1]  # D-16
    sec = rows(
        library_dir,
        "SELECT ID, Attribute, ParentID, Seq FROM djmdMyTag WHERE Name = 'Plugin Section'",
    )
    assert len(sec) == 1 and sec[0][1] == 1 and sec[0][2] == "root"
    tag = rows(
        library_dir, "SELECT ID, Attribute, ParentID, Seq FROM djmdMyTag WHERE Name = 'Plugin Tag'"
    )
    assert len(tag) == 1 and tag[0][1] == 0 and tag[0][2] == sec[0][0] and tag[0][3] == 1
    assert int(tag[0][0]) < 2**32
    assert all("Plugin Tag" in index(rt).by_id[t].my_tags for t in target)
    monkeypatch.setattr(Rekordbox6Database, "commit", real)
    # A second new tag in the now-existing section goes after the first.
    p2 = plan_my_tags(
        rt, add=["Plugin Tag 2"], track_ids=target[:1], create_missing_in="plugin section"
    )
    safety.apply_plan(rt, p2.token)
    seq = rows(library_dir, "SELECT Seq, ParentID FROM djmdMyTag WHERE Name = 'Plugin Tag 2'")
    assert seq == [(2, sec[0][0])]


def test_query_target_and_errors(rt: Runtime) -> None:
    idx = index(rt)
    tag = a_tag(idx)
    p = plan_my_tags(rt, remove=[tag], query=TrackQuery(my_tags_any=[tag]))
    assert p.affected_count == sum(tag in t.my_tags for t in idx.tracks)
    ids = [idx.tracks[0].id]
    for kwargs in (
        {},
        {"add": ["No Such Tag"]},
        {"remove": ["No Such Tag"]},
        {"add": [tag], "remove": [tag]},
    ):
        with pytest.raises(PluginError) as e:
            plan_my_tags(rt, track_ids=ids, **kwargs)  # type: ignore[arg-type]
        assert e.value.code is ErrorCode.INVALID_INPUT
