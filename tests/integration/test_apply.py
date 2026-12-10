"""Every apply_plan path and backup/restore round trips (T7: FR-50 to FR-56, spec §10).

Plans here are test plans built with register_plan; real plan tools arrive
from T8. A PRB plan that creates a playlist stands in for any write.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pyrekordbox.db6.registry import RekordboxAgentRegistry

from trackchat.errors import ErrorCode, PluginError
from trackchat.library import processes
from trackchat.models.plan import Change
from trackchat.runtime import Runtime
from trackchat.safety import approval
from trackchat.safety.plans import Outcome
from trackchat.tools import safety

NAME = "trackchat test playlist"


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path, rekordbox_closed: None) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text("writes_enabled = true\nbulk_threshold = 3\n")
    runtime = Runtime(data, db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


def playlist_count(library_dir: Path, name: str = NAME) -> int:
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        return int(
            conn.execute("SELECT COUNT(*) FROM djmdPlaylist WHERE Name = ?", (name,)).fetchone()[0]
        )
    finally:
        conn.close()


def create_playlist(db: Any) -> Outcome:
    db.create_playlist(NAME)
    return Outcome(applied=1)


def make(rt: Runtime, run: Any = create_playlist, affected: int = 1) -> str:
    state = rt.load_config()
    lib = rt.library(state)
    plan = safety.register_plan(
        rt,
        lib,
        state,
        kind="playlist",
        summary="Create a test playlist",
        changes=[Change(label=NAME, field="playlist", before=None, after="created")],
        affected_count=affected,
        engine="prb",
        run=run,
    )
    return plan.token


def test_apply_success(rt: Runtime, library_dir: Path) -> None:
    usn_before = rt.library(rt.load_config()).info().local_usn
    result = safety.apply_plan(rt, make(rt))
    assert result.applied == 1
    assert playlist_count(library_dir) == 1
    conn = sqlite3.connect(library_dir / "master.db")
    (new_id,) = conn.execute("SELECT ID FROM djmdPlaylist WHERE Name = ?", (NAME,)).fetchone()
    conn.close()
    xml = (library_dir / "masterPlaylists6.xml").read_text()
    assert f'Id="{int(new_id):X}"' in xml  # D-10: commit() saved the XML too
    info = rt.library(rt.load_config()).info()
    assert info.local_usn > usn_before  # commit advanced the USN
    backups = safety.list_backups(rt).backups
    assert [b.backup_id for b in backups] == [result.backup_id]
    assert "master.db" in backups[0].files and "masterPlaylists6.xml" in backups[0].files
    changes = safety.list_changes(rt).changes
    assert changes[0].change_id == result.change_id and changes[0].backup_id == result.backup_id
    assert RekordboxAgentRegistry.__update_sequence__ == []  # D-17
    assert RekordboxAgentRegistry.__update_history__ == []


def test_plan_is_single_use(rt: Runtime) -> None:
    token = make(rt)
    safety.apply_plan(rt, token)
    with pytest.raises(PluginError) as info:
        safety.apply_plan(rt, token)
    assert info.value.code is ErrorCode.PLAN_NOT_FOUND


def test_writes_disabled(rt: Runtime, library_dir: Path) -> None:
    token = make(rt)
    (rt.data_dir / "config.toml").write_text("writes_enabled = false\n")
    with pytest.raises(PluginError) as info:
        safety.apply_plan(rt, token)
    assert info.value.code is ErrorCode.WRITES_DISABLED
    assert "enable_writes" in info.value.message
    assert playlist_count(library_dir) == 0 and not safety.list_backups(rt).backups


def test_rekordbox_running(rt: Runtime, library_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    token = make(rt)
    monkeypatch.setattr(processes, "rekordbox_running", lambda: True)
    with pytest.raises(PluginError) as info:
        safety.apply_plan(rt, token)
    assert info.value.code is ErrorCode.REKORDBOX_RUNNING
    assert playlist_count(library_dir) == 0


def test_stale_plan(rt: Runtime, library_dir: Path) -> None:
    token = make(rt)
    conn = sqlite3.connect(library_dir / "master.db")
    conn.execute("UPDATE agentRegistry SET int_1 = int_1 + 1 WHERE registry_id='localUpdateCount'")
    conn.commit()
    conn.close()
    with pytest.raises(PluginError) as info:
        safety.apply_plan(rt, token)
    assert info.value.code is ErrorCode.PLAN_STALE
    assert playlist_count(library_dir) == 0


def test_count_confirmation(rt: Runtime, library_dir: Path) -> None:
    token = make(rt, affected=5)  # bulk_threshold is 3
    for wrong in (None, 4):
        with pytest.raises(PluginError) as info:
            safety.apply_plan(rt, token, confirm_count=wrong)
        assert info.value.code is ErrorCode.CONFIRMATION_REQUIRED
    assert playlist_count(library_dir) == 0
    assert safety.apply_plan(rt, token, confirm_count=5).applied == 1


def test_failure_rolls_back_and_names_backup(rt: Runtime, library_dir: Path) -> None:
    def half_then_fail(db: Any) -> Outcome:
        db.create_playlist(NAME)
        raise ValueError("boom")

    with pytest.raises(PluginError) as info:
        safety.apply_plan(rt, make(rt, run=half_then_fail))
    assert info.value.code is ErrorCode.WRITE_FAILED
    backup_id = safety.list_backups(rt).backups[0].backup_id
    assert backup_id in info.value.message
    assert playlist_count(library_dir) == 0  # rolled back: one commit per plan (D-16)
    assert RekordboxAgentRegistry.__update_sequence__ == []


def test_restore_round_trip(rt: Runtime, library_dir: Path) -> None:
    first = safety.apply_plan(rt, make(rt))  # backup of the original state
    assert playlist_count(library_dir) == 1
    plan = safety.plan_restore(rt, first.backup_id)
    assert plan.kind == "restore" and plan.changes
    result = safety.apply_plan(rt, plan.token)
    assert playlist_count(library_dir) == 0
    reasons = [b.reason for b in safety.list_backups(rt).backups]
    assert reasons[0] == "pre-restore"
    # Undo the undo: the pre-restore backup brings the playlist back.
    again = safety.apply_plan(rt, safety.plan_restore(rt, result.backup_id).token)
    assert again.applied >= 1 and playlist_count(library_dir) == 1


def test_restore_removes_stale_wal(rt: Runtime, library_dir: Path) -> None:
    first = safety.apply_plan(rt, make(rt))
    meta = json.loads((rt.data_dir / "backups" / first.backup_id / "backup.json").read_text())
    assert meta["had_wal"] == []  # the fixture is not in WAL mode
    (library_dir / "master.db-wal").write_bytes(b"stale")
    safety.apply_plan(rt, safety.plan_restore(rt, first.backup_id).token)
    assert not (library_dir / "master.db-wal").exists()
    assert playlist_count(library_dir) == 0


def test_prune_keeps_backup_keep(rt: Runtime) -> None:
    (rt.data_dir / "config.toml").write_text("writes_enabled = true\nbackup_keep = 2\n")
    for _ in range(3):
        safety.apply_plan(rt, make(rt, run=lambda db: Outcome(applied=0)))
    assert len(safety.list_backups(rt).backups) == 2


def test_unknown_backup(rt: Runtime) -> None:
    for bad in ("nope", "../../etc", "20260101T000000000000Z-x"):
        with pytest.raises(PluginError) as info:
            safety.plan_restore(rt, bad)
        assert info.value.code is ErrorCode.NOT_FOUND


def test_agent_warning(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processes, "agent_running", lambda: True)
    result = safety.apply_plan(rt, make(rt))
    assert any("rekordboxAgent" in w for w in result.warnings)


@pytest.mark.parametrize("answer", ["no", "timeout", "unavailable"])
def test_nothing_is_written_without_the_users_click(
    rt: Runtime, library_dir: Path, monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    """D-38: apply_plan writes only after the user clicks Apply in the TrackChat window."""
    shown: list[list[str]] = []

    def ask(stored: Any) -> str:
        shown.append(approval.preview_lines(stored))
        return answer

    monkeypatch.setattr(safety, "approve", ask)
    token = make(rt)
    with pytest.raises(PluginError) as err:
        safety.apply_plan(rt, token)
    assert err.value.code is ErrorCode.CONFIRMATION_REQUIRED
    assert playlist_count(library_dir) == 0
    assert safety.list_backups(rt).backups == []  # asked before the backup
    assert shown and any(NAME in line for line in shown[0])
    monkeypatch.setattr(safety, "approve", lambda stored: "yes")
    assert safety.apply_plan(rt, token).applied == 1  # the plan is still there to approve
