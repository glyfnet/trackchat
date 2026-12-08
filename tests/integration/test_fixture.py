"""The fixture matches its manifest and the survey's value facts (FR-73, spec §12.1, T2)."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pyrekordbox import Rekordbox6Database

CAMELOT = re.compile(r"^(1[0-2]|[1-9])[ab]$", re.IGNORECASE)
CLASSIC = re.compile(r"^[A-G][#b]?m?$")


@pytest.fixture
def conn(library_dir: Path) -> Iterator[sqlite3.Connection]:
    c = sqlite3.connect(library_dir / "master.db")
    yield c
    c.close()


def test_row_counts_and_schema_match_manifest(
    conn: sqlite3.Connection, manifest: dict[str, Any]
) -> None:
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    assert counts == manifest["row_counts"]
    assert sorted(r[0] for r in conn.execute("SELECT ID FROM djmdContent")) == sorted(
        manifest["track_ids"]
    )


def test_opens_unlocked_with_pyrekordbox(library_dir: Path, manifest: dict[str, Any]) -> None:
    db = Rekordbox6Database(path=library_dir / "master.db", unlock=False)
    try:
        assert db.get_content().count() == manifest["row_counts"]["djmdContent"]
        assert db.get_local_usn() == manifest["local_update_count"]
    finally:
        db.close()
        db.engine.dispose()


def test_coverage_roles(manifest: dict[str, Any]) -> None:
    roles = manifest["roles"]
    for role in ("my_tagged", "in_playlist", "cues", "soft_deleted"):
        assert roles.get(role), role
    assert len(roles["my_tagged"]) >= 3
    file_types = {k for k in roles if k.startswith("file_type:")}
    assert len(file_types) == len(manifest["file_types"])
    for pid, info in manifest["smart_playlists"].items():
        if {"bpm"} == set(info["properties"]) or {"myTag"} == set(info["properties"]):
            assert info["matches_in_fixture"], pid


def test_survey_values(conn: sqlite3.Connection, manifest: dict[str, Any]) -> None:
    """Survey 'Database values': BPM x100, Rating 0-5, StockDate ISO, key notation."""
    bpms = [r[0] for r in conn.execute("SELECT BPM FROM djmdContent WHERE BPM > 0")]
    assert bpms and all(5000 <= b <= 30000 for b in bpms)  # 50-300 BPM, stored x100
    ratings = {r[0] for r in conn.execute("SELECT Rating FROM djmdContent")}
    assert ratings <= {0, 1, 2, 3, 4, 5}
    for (stock,) in conn.execute("SELECT StockDate FROM djmdContent WHERE StockDate != ''"):
        date.fromisoformat(stock)
    spellings = [r[0] for r in conn.execute("SELECT ScaleName FROM djmdKey")]
    assert all(CAMELOT.match(s) or CLASSIC.match(s) for s in spellings)
    colours = [r[0] for r in conn.execute("SELECT Commnt FROM djmdColor ORDER BY SortKey")]
    assert colours == ["Pink", "Red", "Orange", "Yellow", "Green", "Aqua", "Blue", "Purple"]


def test_my_tag_shapes(manifest: dict[str, Any]) -> None:
    """Survey 'My Tags' (Q-03): sections are Attribute 1 under root, tags Attribute 0."""
    for tag in manifest["my_tags"]:
        assert tag["has_uuid"]
        assert (tag["attribute"], tag["parent"]) in {(1, "root"), (0, "id")}
        assert int(tag["id"]) < 2**32
    for row in manifest["song_my_tags"]:
        assert row["id_format"] == "uuid4"
        assert row["track_no"] is None


def test_soft_deleted_rows_are_present(conn: sqlite3.Connection, manifest: dict[str, Any]) -> None:
    deleted = {r[0] for r in conn.execute("SELECT ID FROM djmdContent WHERE rb_local_deleted != 0")}
    assert deleted == set(manifest["roles"]["soft_deleted"])
