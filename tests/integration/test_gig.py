"""check_gig_ready against the fixture (T22: FR-80)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from trackchat.errors import PluginError
from trackchat.library import processes
from trackchat.library.index import LibraryIndex
from trackchat.runtime import Runtime
from trackchat.server import build_server
from trackchat.tools import gig as gig_tool
from trackchat.tools.gig import check_gig_ready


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


def biggest_playlist(idx: LibraryIndex) -> str:
    pid = max(idx.playlist_tracks, key=lambda p: len(idx.playlist_tracks[p]))
    assert idx.playlist_tracks[pid], "fixture has a non-empty playlist"
    return idx.paths[pid]


def test_counts_match_the_playlist(rt: Runtime, idx: LibraryIndex) -> None:
    path = biggest_playlist(idx)
    pid = next(p for p, v in idx.paths.items() if v == path)
    ids = idx.playlist_tracks[pid]
    r = check_gig_ready(rt, path)
    assert r.playlist == path and r.track_count == len(ids)
    assert r.total_length_s == sum(idx.by_id[t].length_s for t in ids)
    assert [i.position for i in r.issues] == sorted(i.position for i in r.issues)
    assert all(1 <= i.position <= len(ids) for i in r.issues)
    for problem, n in r.totals.items():
        assert n == sum(problem in i.problems for i in r.issues)
    assert r.ready == (not any(i.blocking for i in r.issues))


def test_missing_files_block(
    rt: Runtime, idx: LibraryIndex, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gig_tool, "_exists", lambda t: False)
    r = check_gig_ready(rt, biggest_playlist(idx))
    assert not r.ready and r.totals["missing_file"] == r.track_count


def test_paging_and_errors(rt: Runtime, idx: LibraryIndex, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gig_tool, "_exists", lambda t: False)
    path = biggest_playlist(idx)
    r = check_gig_ready(rt, path, offset=1, limit=1)
    assert [i.position for i in r.issues] == ([2] if r.track_count > 1 else [])
    folder = next((p for p, i in idx.playlists.items() if i.kind == "folder"), None)
    if folder:
        with pytest.raises(PluginError):
            check_gig_ready(rt, idx.paths[folder])
    with pytest.raises(PluginError):
        check_gig_ready(rt, path, min_bitrate=5)


def test_over_mcp(rt: Runtime, idx: LibraryIndex) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            return await client.call_tool("check_gig_ready", {"playlist": biggest_playlist(idx)})

    res = asyncio.run(go())
    assert not res.is_error and "ready" in res.structured_content
