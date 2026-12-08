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
    yield tmp_path
