"""create_smart, duplicate, merge and smart-list conversion (T13: FR-33, FR-35, spec §8.3).

Playlists are picked by structure, never by name (FR-72).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter
from pyrekordbox.db6 import smartlist as upstream

from claude_rekordbox.core import smart
from claude_rekordbox.core.keys import parse_key
from claude_rekordbox.core.track import normalise
from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library.index import LibraryIndex
from claude_rekordbox.library.reads import smart_conditions
from claude_rekordbox.models.playlist import PlaylistAction
from claude_rekordbox.models.query import TrackQuery
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.tools import safety
from claude_rekordbox.tools.playlist_change import plan_playlist_change, smart_lookups
from claude_rekordbox.tools.search import search_tracks

ACTION: TypeAdapter[Any] = TypeAdapter(PlaylistAction)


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


def plan(rt: Runtime, **action: Any) -> Any:
    return plan_playlist_change(rt, ACTION.validate_python(action))


def new_id(library_dir: Path, name: str) -> str:
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        rows = conn.execute(
            "SELECT ID FROM djmdPlaylist WHERE Name = ? AND rb_local_deleted = 0", (name,)
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 1
    return str(rows[0][0])


def members(rt: Runtime, pid: str) -> set[str]:
    out: set[str] = set()
    while True:
        page = search_tracks(rt, TrackQuery(in_playlists=[pid], offset=len(out)))
        out |= {t.id for t in page.tracks}
        if len(out) >= page.total or not page.tracks:
            return out


def in_xml(library_dir: Path, pid: str) -> bool:
    return f'Id="{int(pid):X}"' in (library_dir / "masterPlaylists6.xml").read_text("utf-8")


def test_operator_table_matches_pyrekordbox() -> None:
    theirs = {
        str(p.value): sorted(op.name.lower() for op in ops)
        for p, ops in upstream.VALID_OPS.items()
        if p != upstream.Property.MIX_NAME
    }
    assert theirs == {p: sorted(ops) for p, ops in smart.VALID_OPS.items()}
    assert {o.name.lower(): int(o) for o in upstream.Operator} == smart.OPERATORS
    assert {p: upstream.PROPERTY_COLUMN_MAP[p] for p in smart.DATE_PROPERTIES} == smart.DATE_COLUMNS


def test_fixture_smart_lists_round_trip(rt: Runtime) -> None:
    """Every stored condition, described and converted back, is what Rekordbox wrote."""
    idx = index(rt)
    lib = rt.library(rt.load_config())
    lk = smart_lookups(lib)
    checked = 0
    for pid, pl in idx.playlists.items():
        if pl.kind != "smart":
            continue
        _, raws = smart_conditions(lib.db(), pid)
        for r in raws:
            if r.property not in smart.VALID_OPS:
                continue
            d = smart.describe(r, lk)
            back = smart.to_raw(
                d["property"],
                d["operator"],
                d["value"],
                d.get("value2"),
                d.get("unit"),
                lk,
                normalise,
            )
            if r.property == "key" and parse_key(r.value_left):
                assert parse_key(back.value_left) == parse_key(r.value_left)
                back = smart.Raw(back.property, back.operator, r.value_left, r.value_right, r.unit)
            assert back == r
            checked += 1
    if not checked:
        pytest.skip("fixture has no smart playlists")


def test_create_smart_bpm_range(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    bpms = sorted(t.bpm for t in idx.tracks if t.bpm)
    lo, hi = bpms[len(bpms) // 4], bpms[3 * len(bpms) // 4]
    expected = {t.id for t in idx.tracks if t.bpm and lo <= t.bpm <= hi}
    p = plan(
        rt,
        action="create_smart",
        name="Plugin Smart",
        conditions=[{"property": "bpm", "operator": "in_range", "value": lo, "value2": hi}],
    )
    assert f"matching {len(expected)} track(s)" in p.summary
    safety.apply_plan(rt, p.token)
    pid = new_id(library_dir, "Plugin Smart")
    assert in_xml(library_dir, pid)
    _, raws = smart_conditions(rt.library(rt.load_config()).db(), pid)
    assert raws == [smart.Raw("bpm", 5, str(round(lo * 100)), str(round(hi * 100)), "0")]
    assert members(rt, pid) == expected


def test_create_smart_any_with_in_last_and_tag(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    tagged = next((t for t in idx.tracks if t.my_tags), None)
    if tagged is None:
        pytest.skip("no My Tags in the fixture")
    tag = tagged.my_tags[0]
    p = plan(
        rt,
        action="create_smart",
        name="Plugin Any",
        match="any",
        conditions=[
            {"property": "myTag", "operator": "contains", "value": tag},
            {"property": "stockDate", "operator": "in_last", "value": 1200, "unit": "month"},
        ],
    )
    safety.apply_plan(rt, p.token)
    got = members(rt, new_id(library_dir, "Plugin Any"))
    with_tag = {t.id for t in idx.tracks if tag in t.my_tags}
    dated = {t.id for t in idx.tracks if t.added}
    assert got == with_tag | dated


def test_duplicate_regular_and_smart(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    regular = max(
        (p for p, pl in idx.playlists.items() if pl.kind == "playlist"),
        key=lambda p: len(idx.playlist_tracks.get(p, [])),
    )
    p = plan(rt, action="duplicate", playlist=regular, new_name="Plugin Copy")
    assert any("already has" in w for w in p.warnings) is False
    safety.apply_plan(rt, p.token)
    copy = new_id(library_dir, "Plugin Copy")
    assert index(rt).playlist_tracks.get(copy, []) == idx.playlist_tracks[regular]
    assert index(rt).playlists[copy].parent_id == idx.playlists[regular].parent_id

    smart_pid = next((p for p, pl in idx.playlists.items() if pl.kind == "smart"), None)
    if smart_pid is None:
        return
    p = plan(rt, action="duplicate", playlist=smart_pid, new_name="Plugin Smart Copy")
    safety.apply_plan(rt, p.token)
    twin = new_id(library_dir, "Plugin Smart Copy")
    db = rt.library(rt.load_config()).db()
    assert smart_conditions(db, twin) == smart_conditions(db, smart_pid)
    assert index(rt).playlists[twin].kind == "smart"


def test_merge_dedupes_in_first_seen_order(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    a = max(
        (p for p, pl in idx.playlists.items() if pl.kind == "playlist"),
        key=lambda p: len(idx.playlist_tracks.get(p, [])),
    )
    first = idx.playlist_tracks.get(a, [])
    if not first:
        pytest.skip("no non-empty playlist")
    others = [t.id for t in idx.tracks if t.id not in first][:2]
    made = plan(rt, action="create", name="Plugin B", track_ids=[*others, first[0]])
    safety.apply_plan(rt, made.token)
    b = new_id(library_dir, "Plugin B")
    expected = [*first, *others]
    p = plan(rt, action="merge", sources=[a, b], target_name="Plugin Merge")
    assert p.affected_count == len(expected) and "1 duplicate(s)" in p.summary
    safety.apply_plan(rt, p.token)
    after = index(rt)
    assert after.playlist_tracks[new_id(library_dir, "Plugin Merge")] == expected
    assert after.playlist_tracks[a] == first  # the sources are untouched


def test_merge_and_duplicate_refuse_folders(rt: Runtime) -> None:
    idx = index(rt)
    folder = next((p for p, pl in idx.playlists.items() if pl.kind == "folder"), None)
    regular = next(p for p, pl in idx.playlists.items() if pl.kind == "playlist")
    if folder is None:
        pytest.skip("no folders")
    for action in (
        {"action": "duplicate", "playlist": folder, "new_name": "x"},
        {"action": "merge", "sources": [regular, folder], "target_name": "x"},
        {"action": "merge", "sources": [regular, regular], "target_name": "x"},
    ):
        with pytest.raises(PluginError) as e:
            plan(rt, **action)
        assert e.value.code is ErrorCode.INVALID_INPUT
