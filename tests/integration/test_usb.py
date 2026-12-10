"""check_usb_ready against the fixture (T32: FR-88)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from trackchat.core.playlists import descendants
from trackchat.errors import PluginError
from trackchat.library import processes
from trackchat.library.index import LibraryIndex
from trackchat.runtime import Runtime
from trackchat.tools import usb as usb_tool
from trackchat.tools.usb import check_usb_ready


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


@pytest.fixture
def idx(rt: Runtime) -> LibraryIndex:
    return rt.library(rt.load_config()).index()


def folder_with_playlists(idx: LibraryIndex) -> str:
    """The folder whose plain playlists hold the most tracks."""

    def plain(fid: str) -> list[str]:
        return [p for p in descendants(fid, idx.children) if idx.playlists[p].kind == "playlist"]

    folders = [p for p, i in idx.playlists.items() if i.kind == "folder" and plain(p)]
    assert folders, "fixture has a folder with playlists"
    best = max(folders, key=lambda f: sum(len(idx.playlist_tracks.get(p, [])) for p in plain(f)))
    return best


def test_folder_counts_each_track_once(
    rt: Runtime, idx: LibraryIndex, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(usb_tool, "_file_size", lambda t: 1000)
    fid = folder_with_playlists(idx)
    under = [p for p in descendants(fid, idx.children) if idx.playlists[p].kind == "playlist"]
    plain_ids = {t for p in under for t in idx.playlist_tracks.get(p, [])}
    r = check_usb_ready(rt, idx.paths[fid], usb_capacity_gb=1000)
    assert r.root == idx.paths[fid]
    assert r.playlist_count >= len(under)
    assert r.track_count >= len(plain_ids)
    assert r.total_bytes == 1000 * r.track_count and r.fits is True
    assert all(i.playlists for i in r.issues)
    assert r.ready == (not any(i.blocking for i in r.issues))
    assert [i.blocking for i in r.issues] == sorted((i.blocking for i in r.issues), reverse=True)


def test_missing_files_block_and_dont_count_towards_size(
    rt: Runtime, idx: LibraryIndex, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(usb_tool, "_file_size", lambda t: None)
    r = check_usb_ready(rt, idx.paths[folder_with_playlists(idx)])
    if r.track_count:
        assert not r.ready and r.totals["missing_file"] == r.track_count
    assert r.total_bytes == 0 and r.fits is None


def test_one_playlist_and_errors(rt: Runtime, idx: LibraryIndex) -> None:
    pid = max(idx.playlist_tracks, key=lambda p: len(idx.playlist_tracks[p]))
    r = check_usb_ready(rt, idx.paths[pid], limit=1)
    assert r.playlist_count == 1 and len(r.issues) <= 1
    with pytest.raises(PluginError):
        check_usb_ready(rt, idx.paths[pid], usb_capacity_gb=0)
    with pytest.raises(PluginError):
        check_usb_ready(rt, idx.paths[pid], offset=-1)
    empty = next(
        (
            p
            for p, i in idx.playlists.items()
            if i.kind == "folder"
            and not any(idx.playlists[c].kind != "folder" for c in descendants(p, idx.children))
        ),
        None,
    )
    if empty:
        with pytest.raises(PluginError):
            check_usb_ready(rt, idx.paths[empty])
