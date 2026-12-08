"""Upstream behaviour the design relies on (spec §12.2). These fail loudly on a version bump."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pyrekordbox import Rekordbox6Database
from pyrekordbox.db6.registry import RekordboxAgentRegistry
from rekordbox_edit.api import edit
from rekordbox_edit.models import EditRequest
from sqlalchemy import text

from claude_rekordbox.library.writes import write_handle


@pytest.fixture
def db_path(library_dir: Path, rekordbox_closed: None) -> Path:
    return library_dir / "master.db"


@pytest.fixture
def live_track(manifest: dict[str, Any]) -> str:
    dead = set(manifest["roles"]["soft_deleted"])
    return next(t for t in manifest["track_ids"] if t not in dead)


def usn(path: Path) -> int:
    conn = sqlite3.connect(path)
    try:
        return int(
            conn.execute(
                "SELECT int_1 FROM agentRegistry WHERE registry_id='localUpdateCount'"
            ).fetchone()[0]
        )
    finally:
        conn.close()


@pytest.fixture
def db(db_path: Path) -> Iterator[Rekordbox6Database]:
    with write_handle(db_path, unlock=False) as handle:
        yield handle


def test_rbe_edit_dry_run_ops_and_usn(db_path: Path, live_track: str) -> None:
    """D-09: dry_run= and ops= exist; replaying ops writes them; RBE advances local_usn."""
    req = EditRequest(track_ids=[live_track], field="Comment", replace_value="contract-test")
    with write_handle(db_path, unlock=False) as db:
        planned = edit(db, req, dry_run=True).result.edits
    assert [op.id for op in planned] == [live_track]
    before = usn(db_path)
    with write_handle(db_path, unlock=False) as db:
        result = edit(db, req, ops=planned).result
    assert [op.id for op in result.edits] == [live_track] and not result.skipped
    assert usn(db_path) > before


def test_rbe_replay_checks_rows_not_values(db_path: Path, live_track: str) -> None:
    """RBE re-checks that the row exists (and file checks for FolderPath), but does not
    compare field values: a value changed after planning is overwritten. The plugin's
    fingerprint check (PLAN_STALE) is what catches outside changes (survey)."""
    req = EditRequest(track_ids=[live_track], field="Comment", replace_value="contract-test")
    with write_handle(db_path, unlock=False) as db:
        planned = edit(db, req, dry_run=True).result.edits
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE djmdContent SET Commnt = 'changed elsewhere' WHERE ID = ?", (live_track,))
    conn.commit()
    conn.close()
    with write_handle(db_path, unlock=False) as db:
        result = edit(db, req, ops=planned).result
    assert [op.id for op in result.edits] == [live_track]  # not detected

    conn = sqlite3.connect(db_path)
    conn.execute("DELETE FROM djmdContent WHERE ID = ?", (live_track,))
    conn.commit()
    conn.close()
    with write_handle(db_path, unlock=False) as db:
        result = edit(db, req, ops=planned).result
    assert not result.edits
    assert [str(s.reason) for s in result.skipped] == ["db_or_fs_changed"]


def test_commit_saves_xml_and_advances_usn(db_path: Path, library_dir: Path) -> None:
    before = usn(db_path)
    with write_handle(db_path, unlock=False) as db:
        pl = db.create_playlist("contract playlist")
        new_id = int(pl.ID)
        db.commit()
    assert usn(db_path) > before
    assert f'Id="{new_id:X}"' in (library_dir / "masterPlaylists6.xml").read_text()
    assert RekordboxAgentRegistry.__update_sequence__ == []  # write_handle cleared it


def test_delete_playlist_deletes_folder_descendants(db_path: Path) -> None:
    """Spec §6.4 rule 4: pyrekordbox does not ask, so the plugin's guard is needed."""
    with write_handle(db_path, unlock=False) as db:
        folder = db.create_playlist_folder("contract folder")
        child = db.create_playlist("contract child", parent=folder)
        child_id = str(child.ID)
        db.commit()
        db.delete_playlist(folder)
        db.commit()
    conn = sqlite3.connect(db_path)
    try:
        assert (
            conn.execute("SELECT 1 FROM djmdPlaylist WHERE ID = ?", (child_id,)).fetchone() is None
        )
    finally:
        conn.close()


def test_select_sends_no_begin(db: Rekordbox6Database) -> None:
    """RBE research: reads are not a snapshot, so no retry logic is needed."""
    raw = db.session.connection().connection.driver_connection
    seen: list[str] = []
    raw.set_trace_callback(seen.append)
    try:
        db.session.execute(text("SELECT COUNT(*) FROM djmdContent")).scalar()
    finally:
        raw.set_trace_callback(None)
    assert seen and not any(s.strip().upper().startswith("BEGIN") for s in seen)
