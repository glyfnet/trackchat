"""match_tracklist against the fixture (T24: FR-82). Lines are built at run time."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from trackchat.core.duplicates import duplicate_key
from trackchat.errors import PluginError
from trackchat.library import processes
from trackchat.library.index import LibraryIndex
from trackchat.runtime import Runtime
from trackchat.server import build_server
from trackchat.tools.tracklist import match_tracklist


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


def test_owned_and_missing(rt: Runtime, idx: LibraryIndex) -> None:
    named = [t for t in idx.tracks if duplicate_key(t)][:10]
    assert named, "fixture has tracks with artist and title"
    lines = [f"{i:02d}. {t.artist} - {t.title} [Label]" for i, t in enumerate(named, 1)]
    lines.insert(3, "Qzxv Wplk - Mmmrrrgh Fffttt")
    r = match_tracklist(rt, "\n".join(lines))
    assert r.total_lines == len(named) + 1
    assert r.counts["missing"] >= 1 and "Qzxv Wplk - Mmmrrrgh Fffttt" in r.missing_lines
    assert r.counts["owned"] == len(named)
    for line, t in zip([ln for ln in r.lines if ln.status == "owned"], named, strict=True):
        best = idx.by_id[line.matches[0].track.id]
        assert duplicate_key(best) == duplicate_key(t)
    assert len(r.owned_track_ids) == len(named)


def test_paging_and_limits(rt: Runtime) -> None:
    r = match_tracklist(rt, "A - B\nC - D\nE - F", offset=1, limit=1)
    assert [ln.line_no for ln in r.lines] == [2] and r.total_lines == 3
    with pytest.raises(PluginError):
        match_tracklist(rt, "  \n\n")
    with pytest.raises(PluginError):
        match_tracklist(rt, "\n".join(f"A - {i}" for i in range(501)))


def test_over_mcp(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            return await client.call_tool("match_tracklist", {"tracklist": "A - B"})

    res = asyncio.run(go())
    assert not res.is_error and "counts" in res.structured_content
