"""compare_usb and the export.pdb reader against the copied stick (T33: FR-89).

Needs tests/fixtures/usb/ from `make fixture-usb`; skipped without it.
Asserts on structure and counts only (FR-72). export.pdb is read as bytes;
the SQLite files in the copy are never opened.
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from trackchat.device import pdb, stick
from trackchat.library import processes
from trackchat.runtime import Runtime
from trackchat.tools import usb as usb_tool
from trackchat.tools.usb import compare_usb

USB = Path(__file__).resolve().parent.parent / "fixtures" / "usb"
pytestmark = pytest.mark.skipif(
    not (USB / stick.EXPORT).is_file(), reason="no USB fixture: run `make fixture-usb`"
)


def fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


@pytest.fixture(scope="module")
def contents() -> set[str]:
    lines = (USB / "contents.tsv").read_text(encoding="utf-8").splitlines()
    return {fold(line.split("\t")[0]) for line in lines if line}


@pytest.fixture(scope="module")
def export() -> pdb.PdbExport:
    return pdb.read_export(USB / stick.EXPORT)


@pytest.fixture(autouse=True)
def no_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processes, "rekordbox_running", lambda: False)
    monkeypatch.setattr(processes, "agent_running", lambda: False)


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path) -> Iterator[Runtime]:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "config.toml").write_text("page_size = 200\n")
    runtime = Runtime(tmp_path / "data", db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


def test_reader_matches_the_stick(export: pdb.PdbExport, contents: set[str]) -> None:
    manifest = json.loads((USB / "manifest.json").read_text())
    assert export.tracks and len(export.tracks) <= manifest["contents_files"]
    assert all(fold(t.file_path) in contents for t in export.tracks.values())
    assert all(t.analyze_path.startswith("/PIONEER/USBANLZ/") for t in export.tracks.values())
    assert all(t.bpm is None or 40 <= t.bpm <= 300 for t in export.tracks.values())
    assert all(0 <= t.rating <= 5 for t in export.tracks.values())
    lists = export.playlists.values()
    assert all(p.parent_id == 0 or p.parent_id in export.playlists for p in lists)
    assert all(tid in export.tracks for p in lists for tid in p.track_ids)
    assert not any(p.track_ids for p in lists if p.is_folder)


def test_compare_with_the_sample_library(
    rt: Runtime,
    export: pdb.PdbExport,
    contents: set[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def on_stick(root: Path) -> Callable[[str], bool]:
        return lambda rel: fold(rel) in contents

    monkeypatch.setattr(usb_tool, "_file_on_stick", on_stick)
    r = compare_usb(rt, str(USB))
    assert r.compared == "export.pdb" and r.root is None
    assert r.has_onelibrary == (USB / stick.ONELIBRARY).is_file()
    assert r.stick_track_count == len(export.tracks)
    assert r.stick_playlist_count == sum(not p.is_folder for p in export.playlists.values())
    assert r.totals["file_missing"] == 0
    statuses = [p.status for p in r.playlists]
    assert "same" not in statuses  # only playlists a sync would change are listed
    assert r.totals["different"] == statuses.count("different")
    assert r.totals["missing_on_stick"] == 0  # matched by path, so all found
    assert all(p.stick_path for p in r.playlists)
    assert r.in_sync == (not r.tracks and not r.only_on_stick and not r.playlists)
    for t in r.tracks:
        assert 1 <= len(t.playlists) <= 3
        assert t.playlist_count >= len(t.playlists)
    for t in r.tracks:
        assert t.problem in {"not_on_stick", "stale"}
        assert (t.problem == "stale") == bool(t.fields)
