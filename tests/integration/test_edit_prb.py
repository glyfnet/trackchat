"""plan_track_edit for the fields written through pyrekordbox (T12: FR-22, FR-24, spec §6.4)."""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pyrekordbox import Rekordbox6Database
from pyrekordbox.db6.registry import RekordboxAgentRegistry

from claude_rekordbox.core.keys import all_keys, parse_key
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.tools import safety
from claude_rekordbox.tools.edit import plan_track_edit


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path, rekordbox_closed: None) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text("writes_enabled = true\nbulk_threshold = 1000\n")
    runtime = Runtime(data, db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


@pytest.fixture
def ids(rt: Runtime) -> list[str]:
    return [t.id for t in rt.library(rt.load_config()).index().tracks]


def rows(library_dir: Path, sql: str, *args: object) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        return list(conn.execute(sql, args))
    finally:
        conn.close()


def one(library_dir: Path, sql: str, *args: object) -> Any:
    return rows(library_dir, sql, *args)[0][0]


def test_colour_set_then_clear(rt: Runtime, library_dir: Path, ids: list[str]) -> None:
    targets = ids[:2]
    plan = plan_track_edit(rt, "Colour", value="aqua", track_ids=targets)
    assert plan.affected_count == 2 and all(c.after == "Aqua" for c in plan.changes)
    assert RekordboxAgentRegistry.__update_sequence__ == []
    usn = one(library_dir, "SELECT int_1 FROM agentRegistry WHERE registry_id='localUpdateCount'")
    safety.apply_plan(rt, plan.token)
    aqua = one(library_dir, "SELECT ID FROM djmdColor WHERE Commnt = 'Aqua'")
    for t in targets:
        assert one(library_dir, "SELECT ColorID FROM djmdContent WHERE ID = ?", t) == str(aqua)
    assert (
        one(library_dir, "SELECT int_1 FROM agentRegistry WHERE registry_id='localUpdateCount'")
        > usn
    )
    again = plan_track_edit(rt, "Colour", value="Aqua", track_ids=targets)
    assert again.affected_count == 0 and {s.reason for s in again.skipped} == {"no_change"}
    clear = plan_track_edit(rt, "Colour", value="none", track_ids=targets)
    assert clear.affected_count == 2
    safety.apply_plan(rt, clear.token)
    assert one(library_dir, "SELECT ColorID FROM djmdContent WHERE ID = ?", targets[0]) == "0"


def test_key_uses_most_used_row(rt: Runtime, library_dir: Path, ids: list[str]) -> None:
    key_rows = rows(
        library_dir,
        "SELECT k.ID, k.ScaleName, (SELECT COUNT(*) FROM djmdContent c "
        "WHERE c.KeyID = k.ID AND c.rb_local_deleted = 0) FROM djmdKey k",
    )
    by_key: dict[Any, list[tuple[str, int]]] = {}
    for kid, name, uses in key_rows:
        if (k := parse_key(name)) is not None:
            by_key.setdefault(k, []).append((str(kid), uses))
    target_key = max(by_key, key=lambda k: max(u for _, u in by_key[k]))
    best_row = max(by_key[target_key], key=lambda r: (r[1], r[0]))[0]
    idx = rt.library(rt.load_config()).index()
    victims = [t for t in ids if idx.by_id[t].key != target_key][:2]
    plan = plan_track_edit(rt, "Key", value=target_key.classic, track_ids=victims)
    assert plan.affected_count == len(victims)
    assert all(c.after == target_key.camelot for c in plan.changes)
    assert any("re-analysed" in w for w in plan.warnings)
    safety.apply_plan(rt, plan.token)
    for t in victims:
        assert one(library_dir, "SELECT KeyID FROM djmdContent WHERE ID = ?", t) == best_row
    missing = [k for k in all_keys() if k not in by_key]
    if missing:
        nope = plan_track_edit(rt, "Key", value=missing[0].camelot, track_ids=victims)
        assert nope.affected_count == 0
        assert {s.reason for s in nope.skipped} == {"key_not_found"}
    clear = plan_track_edit(rt, "Key", value="", track_ids=victims[:1])
    safety.apply_plan(rt, clear.token)
    assert one(library_dir, "SELECT KeyID FROM djmdContent WHERE ID = ?", victims[0]) == "0"
    assert rows(library_dir, "SELECT COUNT(*) FROM djmdKey") == [(len(key_rows),)]  # no new rows


def test_remixer_creates_and_reuses_artist(
    rt: Runtime, library_dir: Path, ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "Plugin Test Remixer"
    targets = ids[:3]
    plan = plan_track_edit(rt, "Remixer", value=name, track_ids=targets)
    assert any(name in w for w in plan.warnings if w.startswith("New artist"))
    commits: list[int] = []
    real = Rekordbox6Database.commit

    def counting(self: Rekordbox6Database, *a: Any, **k: Any) -> None:
        commits.append(1)
        real(self, *a, **k)

    monkeypatch.setattr(Rekordbox6Database, "commit", counting)
    safety.apply_plan(rt, plan.token)
    assert commits == [1]  # D-16
    artist_ids = rows(library_dir, "SELECT ID FROM djmdArtist WHERE Name = ?", name)
    assert len(artist_ids) == 1
    got = Counter(
        one(library_dir, "SELECT RemixerID FROM djmdContent WHERE ID = ?", t) for t in targets
    )
    assert got == {artist_ids[0][0]: 3}
    # match/replace on the new name points the track at another (new) artist row.
    edit = plan_track_edit(rt, "Remixer", match="Test", replace="Probe", track_ids=targets[:1])
    assert edit.changes[0].after == "Plugin Probe Remixer"
    safety.apply_plan(rt, edit.token)
    assert rows(library_dir, "SELECT COUNT(*) FROM djmdArtist WHERE Name = ?", name) == [(1,)]
    clear = plan_track_edit(rt, "Remixer", value="", track_ids=targets[1:2])
    safety.apply_plan(rt, clear.token)
    assert one(library_dir, "SELECT RemixerID FROM djmdContent WHERE ID = ?", targets[1]) is None


def test_original_artist_reuses_existing(rt: Runtime, library_dir: Path, ids: list[str]) -> None:
    idx = rt.library(rt.load_config()).index()
    donor = next((t for t in idx.tracks if t.artist), None)
    if donor is None:
        pytest.skip("no track with an artist")
    before = one(library_dir, "SELECT COUNT(*) FROM djmdArtist")
    target = next(t for t in ids if t != donor.id)
    plan = plan_track_edit(rt, "OriginalArtist", value=donor.artist, track_ids=[target])
    assert not any(w.startswith("New artist") for w in plan.warnings)
    safety.apply_plan(rt, plan.token)
    assert one(library_dir, "SELECT COUNT(*) FROM djmdArtist") == before
    assert rt.library(rt.load_config()).index().by_id[target].original_artist == donor.artist
