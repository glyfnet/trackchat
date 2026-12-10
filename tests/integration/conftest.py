"""Shared fixtures for tests that need the local test library (FR-73, FR-74).

The fixture under tests/fixtures/ is built by `make fixture` and never
committed. Without it every test here is skipped with a message. Tests work
on a temp copy and assert on structure, counts and IDs from the manifest,
never on titles or paths (FR-72).
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures"
FIXTURE_DB = FIXTURE_DIR / "master.db"
MANIFEST = FIXTURE_DIR / "manifest.json"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    here = Path(__file__).parent
    for item in items:
        if here in Path(str(item.fspath)).parents:
            item.add_marker(pytest.mark.integration)
            if not (FIXTURE_DB.exists() and MANIFEST.exists()):
                item.add_marker(
                    pytest.mark.skip(reason="no test fixture: run `make fixture` (FR-74)")
                )


@pytest.fixture(scope="session")
def manifest() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(MANIFEST.read_text())
    return data


@pytest.fixture
def library_dir(tmp_path: Path) -> Iterator[Path]:
    """A fresh copy of the fixture library, safe to open and change."""
    for name in ("master.db", "masterPlaylists6.xml"):
        if (FIXTURE_DIR / name).exists():
            shutil.copy2(FIXTURE_DIR / name, tmp_path / name)
    if (FIXTURE_DIR / "share").is_dir():  # analysis files (T38)
        shutil.copytree(FIXTURE_DIR / "share", tmp_path / "share")
    yield tmp_path


@pytest.fixture
def rekordbox_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Pretend Rekordbox is closed for every layer that checks, and keep RBE's lock
    file out of the user's data folder. Rekordbox may really be running (spec §12.2)."""
    import pyrekordbox.db6.database as prb_db
    import rekordbox_edit.api._utils as rbe_utils
    import rekordbox_edit.locking as rbe_locking

    from trackchat.library import processes

    monkeypatch.setattr(prb_db, "get_rekordbox_pid", lambda *a, **k: 0)
    monkeypatch.setattr(rbe_utils, "get_rekordbox_pid", lambda *a, **k: 0)
    monkeypatch.setattr(rbe_locking, "_LOCK_DIR", tmp_path / "rbe-locks")
    monkeypatch.setattr(processes, "rekordbox_running", lambda: False)
    monkeypatch.setattr(processes, "agent_running", lambda: False)
