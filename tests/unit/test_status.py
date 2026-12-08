"""get_library_status without a library (spec §6.1: the server starts anyway)."""

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from claude_rekordbox.library import fingerprint, processes
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.safety.backup import latest_backup_time
from claude_rekordbox.tools.status import decide_mode, library_status


@pytest.fixture(autouse=True)
def no_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processes, "rekordbox_running", lambda: False)
    monkeypatch.setattr(processes, "agent_running", lambda: False)


@pytest.fixture
def rt(tmp_path: Path) -> Iterator[Runtime]:
    runtime = Runtime(tmp_path, db_path=tmp_path / "missing" / "master.db")
    yield runtime
    runtime.close()


def test_decide_mode() -> None:
    assert decide_mode(found=False, schema_ok=True, writes_enabled=True) == "no_library"
    assert (
        decide_mode(found=True, schema_ok=False, writes_enabled=True) == "read_only_unknown_schema"
    )
    assert decide_mode(found=True, schema_ok=True, writes_enabled=False) == "read_only"
    assert decide_mode(found=True, schema_ok=True, writes_enabled=True) == "read_write"


def test_no_library(rt: Runtime) -> None:
    status = library_status(rt)
    assert status.mode == "no_library"
    assert status.db_path is None and status.track_count is None
    assert status.writes_enabled is False
    assert any("LIBRARY" not in h and "missing" in h for h in status.hints)


def test_config_problem_is_reported(rt: Runtime) -> None:
    (rt.data_dir / "config.toml").write_text("nope = 1\n")
    status = library_status(rt)
    assert status.config_problem is not None and "nope" in status.config_problem
    assert status.writes_enabled is False


def test_running_processes_add_hints(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processes, "rekordbox_running", lambda: True)
    monkeypatch.setattr(processes, "agent_running", lambda: True)
    status = library_status(rt)
    assert status.rekordbox_running and status.rekordbox_agent_running
    assert any("Rekordbox is running" in h for h in status.hints)


def test_latest_backup_time(tmp_path: Path) -> None:
    assert latest_backup_time(tmp_path) is None
    for name, when in [("a", "2026-12-01T10:00:00+00:00"), ("b", "2026-12-03T10:00:00+00:00")]:
        (tmp_path / "backups" / name).mkdir(parents=True)
        meta = {"backup_id": name, "created_at": when, "reason": "r", "files": {}}
        (tmp_path / "backups" / name / "backup.json").write_text(json.dumps(meta))
    (tmp_path / "backups" / "broken").mkdir()
    (tmp_path / "backups" / "broken" / "backup.json").write_text("{")
    latest = latest_backup_time(tmp_path)
    assert latest is not None and latest.day == 3


def test_fingerprint_changes_with_files(tmp_path: Path) -> None:
    (tmp_path / "master.db").write_bytes(b"x")
    a = fingerprint.compute(tmp_path, 5)
    assert a == fingerprint.compute(tmp_path, 5)
    assert a != fingerprint.compute(tmp_path, 6)
    (tmp_path / "master.db-wal").write_bytes(b"y")
    assert a != fingerprint.compute(tmp_path, 5)
    st = os.stat(tmp_path / "master.db")
    os.utime(tmp_path / "master.db", ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    assert fingerprint.compute(tmp_path, 5).files != a.files
