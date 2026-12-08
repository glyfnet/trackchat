"""Play history against the fixture (T23: FR-81)."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from trackchat.errors import PluginError
from trackchat.library import processes
from trackchat.library.index import LibraryIndex
from trackchat.models.query import TrackQuery
from trackchat.runtime import Runtime
from trackchat.server import build_server
from trackchat.tools.history import get_history_tracks, list_history
from trackchat.tools.search import search_tracks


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


def raw_sessions(library_dir: Path) -> dict[str, tuple[date, list[str]]]:
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        sessions = {
            str(i): (date.fromisoformat(str(d)[:10]), [])
            for i, d in conn.execute(
                "SELECT ID, DateCreated FROM djmdHistory WHERE Attribute = 0 "
                "AND COALESCE(rb_local_deleted, 0) = 0"
            )
        }
        for hid, cid in conn.execute(
            "SELECT HistoryID, ContentID FROM djmdSongHistory "
            "WHERE COALESCE(rb_local_deleted, 0) = 0 ORDER BY TrackNo"
        ):
            if str(hid) in sessions:
                sessions[str(hid)][1].append(str(cid))
        return sessions
    finally:
        conn.close()


def all_ids(rt: Runtime, q: TrackQuery) -> set[str]:
    out: set[str] = set()
    offset = 0
    while True:
        page = search_tracks(rt, q.model_copy(update={"offset": offset}))
        out.update(t.id for t in page.tracks)
        offset += len(page.tracks)
        if not page.tracks or offset >= page.total:
            return out


def test_list_history(rt: Runtime, idx: LibraryIndex, library_dir: Path) -> None:
    raw = raw_sessions(library_dir)
    if not raw:
        pytest.skip("fixture has no history")
    r = list_history(rt)
    assert r.total == len(raw)
    dates = [s.date for s in r.sessions]
    assert dates == sorted(dates, reverse=True)  # type: ignore[type-var]
    for s in r.sessions:
        assert s.track_count == sum(c in idx.by_id for c in raw[s.id][1])
    newest = max(d for d, _ in raw.values())
    assert {s.id for s in list_history(rt, since=newest).sessions} == {
        i for i, (d, _) in raw.items() if d >= newest
    }
    assert list_history(rt, until=date(1990, 1, 1)).total == 0


def test_history_tracks_in_play_order(rt: Runtime, idx: LibraryIndex, library_dir: Path) -> None:
    raw = raw_sessions(library_dir)
    if not raw:
        pytest.skip("fixture has no history")
    sid, (_, songs) = max(raw.items(), key=lambda kv: len(kv[1][1]))
    r = get_history_tracks(rt, sid)
    assert [t.id for t in r.tracks] == [c for c in songs if c in idx.by_id]
    names = [s.name for s in list_history(rt).sessions]
    if names.count(r.session.name) == 1:
        assert get_history_tracks(rt, r.session.name).session.id == sid
    with pytest.raises(PluginError):
        get_history_tracks(rt, "no such session")


def test_played_since_filters(rt: Runtime, idx: LibraryIndex, library_dir: Path) -> None:
    raw = raw_sessions(library_dir)
    if not raw:
        pytest.skip("fixture has no history")
    since = min(d for d, _ in raw.values())
    played = {c for _, songs in raw.values() for c in songs if c in idx.by_id}
    assert all_ids(rt, TrackQuery(played_since=since)) == played
    rest = all_ids(rt, TrackQuery(not_played_since=since))
    assert rest == {t.id for t in idx.tracks} - played
    assert all_ids(rt, TrackQuery(played_since=date(2999, 1, 1))) == set()


def test_over_mcp(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            return await client.call_tool("list_history", {})

    res = asyncio.run(go())
    assert not res.is_error and "sessions" in res.structured_content
