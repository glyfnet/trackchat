"""export_playlist against the fixture (T25: FR-83). Nothing is written."""

from __future__ import annotations

import asyncio
import csv
import io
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
from trackchat.tools.export import export_playlist


@pytest.fixture(autouse=True)
def no_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processes, "rekordbox_running", lambda: False)
    monkeypatch.setattr(processes, "agent_running", lambda: False)


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path) -> Iterator[Runtime]:
    (tmp_path / "data").mkdir()
    runtime = Runtime(tmp_path / "data", db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


@pytest.fixture
def idx(rt: Runtime) -> LibraryIndex:
    return rt.library(rt.load_config()).index()


def biggest(idx: LibraryIndex) -> tuple[str, list[str]]:
    pid = max(idx.playlist_tracks, key=lambda p: len(idx.playlist_tracks[p]))
    return idx.paths[pid], idx.playlist_tracks[pid]


def test_formats_follow_playlist_order(rt: Runtime, idx: LibraryIndex) -> None:
    path, ids = biggest(idx)
    m3u = export_playlist(rt, path, "m3u8")
    assert m3u.track_count == len(ids) and m3u.playlist == path
    lines = m3u.content.splitlines()
    assert lines[0] == "#EXTM3U" and lines[2::2] == [idx.by_id[t].path for t in ids]
    rows = list(csv.DictReader(io.StringIO(export_playlist(rt, path, "csv").content)))
    assert [r["position"] for r in rows] == [str(i) for i in range(1, len(ids) + 1)]
    assert [r["path"] for r in rows] == [idx.by_id[t].path for t in ids]
    text = export_playlist(rt, path, "setlist")
    assert text.content.splitlines()[0] == path and text.suggested_filename.endswith(".txt")
    assert len(text.content.splitlines()) == 3 + len(ids)


def test_smart_playlist_and_folder(rt: Runtime, idx: LibraryIndex) -> None:
    smart = next((p for p, i in idx.playlists.items() if i.kind == "smart"), None)
    if smart:
        r = export_playlist(rt, idx.paths[smart], "csv", with_paths=False)
        assert "path" not in r.content.splitlines()[0]
    folder = next((p for p, i in idx.playlists.items() if i.kind == "folder"), None)
    if folder:
        with pytest.raises(PluginError):
            export_playlist(rt, idx.paths[folder])


def test_over_mcp(rt: Runtime, idx: LibraryIndex) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            return await client.call_tool("export_playlist", {"playlist": biggest(idx)[0]})

    res = asyncio.run(go())
    assert not res.is_error and res.structured_content["content"]
