"""Opening the fixture library and reporting its status (T3: FR-01 to FR-03, NFR-10)."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from pyrekordbox.db6.registry import RekordboxAgentRegistry

from claude_rekordbox.library import processes
from claude_rekordbox.library.session import Library
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.server import build_server
from claude_rekordbox.tools.status import library_status


@pytest.fixture(autouse=True)
def no_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processes, "rekordbox_running", lambda: False)
    monkeypatch.setattr(processes, "agent_running", lambda: False)


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    runtime = Runtime(data, db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


def live_counts(library_dir: Path) -> tuple[int, int]:
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        tracks = conn.execute(
            "SELECT COUNT(*) FROM djmdContent WHERE rb_local_deleted = 0 AND ServiceID = 0"
        ).fetchone()[0]
        playlists = conn.execute(
            "SELECT COUNT(*) FROM djmdPlaylist WHERE Attribute IN (0, 4) "
            "AND ID NOT IN ('100000', '200000') AND rb_local_deleted = 0"
        ).fetchone()[0]
    finally:
        conn.close()
    return tracks, playlists


def test_status_reports_live_counts(
    rt: Runtime, library_dir: Path, manifest: dict[str, Any]
) -> None:
    status = library_status(rt)
    assert status.mode == "read_only"
    assert status.schema_issues == []
    tracks, playlists = live_counts(library_dir)
    assert (status.track_count, status.playlist_count) == (tracks, playlists)
    # Tombstones are not counted (survey, "Soft-deleted rows").
    assert status.track_count == len(manifest["track_ids"]) - len(manifest["roles"]["soft_deleted"])
    assert status.db_version == manifest["db_version"]
    assert any("writes_enabled = true" in h for h in status.hints)


def test_writes_enabled_is_reread_each_call(rt: Runtime) -> None:
    assert library_status(rt).mode == "read_only"
    (rt.data_dir / "config.toml").write_text("writes_enabled = true\n")
    status = library_status(rt)
    assert status.mode == "read_write" and status.writes_enabled


def test_reopens_after_external_change(library_dir: Path) -> None:
    lib = Library(library_dir / "master.db", unlock=False)
    try:
        before = lib.info()
        conn = sqlite3.connect(library_dir / "master.db")
        conn.execute(
            "UPDATE agentRegistry SET int_1 = int_1 + 1 WHERE registry_id = 'localUpdateCount'"
        )
        conn.execute(
            "UPDATE djmdContent SET rb_local_deleted = 1 WHERE rb_local_deleted = 0 "
            "AND ID = (SELECT MIN(ID) FROM djmdContent WHERE rb_local_deleted = 0)"
        )
        conn.commit()
        conn.close()
        handle = lib.db()
        after = lib.info()
        assert lib.db() is handle  # no further change, no reopen
        assert after.local_usn == before.local_usn + 1
        assert after.track_count == before.track_count - 1
    finally:
        lib.close()


def test_unknown_schema_is_read_only(rt: Runtime, library_dir: Path) -> None:
    conn = sqlite3.connect(library_dir / "master.db")
    conn.execute("ALTER TABLE djmdContent DROP COLUMN StockDate")
    conn.commit()
    conn.close()
    (rt.data_dir / "config.toml").write_text("writes_enabled = true\n")
    status = library_status(rt)
    assert status.mode == "read_only_unknown_schema"
    assert status.writes_enabled is False
    assert "missing column djmdContent.StockDate" in status.schema_issues


def test_status_leaves_change_tracker_empty(rt: Runtime) -> None:
    library_status(rt)
    assert RekordboxAgentRegistry.__update_sequence__ == []  # D-17


def test_status_over_mcp(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            return await client.call_tool("get_library_status", {})

    result = asyncio.run(go())
    assert not result.is_error
    assert result.structured_content is not None
    assert result.structured_content["mode"] == "read_only"
    assert result.structured_content["track_count"] > 0


@pytest.mark.parametrize(
    ("sql", "issue"),
    [
        ("DELETE FROM agentRegistry WHERE registry_id = 'localUpdateCount'", "localUpdateCount"),
        ("DROP TABLE djmdSongMyTag", "missing table djmdSongMyTag"),
    ],
)
def test_schema_problems_are_named(rt: Runtime, library_dir: Path, sql: str, issue: str) -> None:
    conn = sqlite3.connect(library_dir / "master.db")
    conn.execute(sql)
    conn.commit()
    conn.close()
    status = library_status(rt)
    assert status.mode == "read_only_unknown_schema"
    assert any(issue in i for i in status.schema_issues)


def test_doctor_reports_the_fixture(rt: Runtime) -> None:
    """NFR-09: the setup check opens the library read-only and reports counts."""
    from claude_rekordbox import doctor

    checks = doctor.run_checks(rt, which=lambda _: None)
    library = [c for c in checks if c.name == "library"]
    assert [c.level for c in library] == ["OK"]
    assert " tracks, " in library[0].detail
    assert not any(c.level == "FAIL" for c in checks)
