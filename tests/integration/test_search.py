"""Index, search_tracks and get_track against the fixture (T4: FR-10, FR-12, FR-13, NFR-03/04).

Values used in queries (tag names, BPMs) are read from the fixture at test
time; nothing from the library is written into this file (FR-72).
"""

from __future__ import annotations

import asyncio
import re
import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from pyrekordbox.db6.registry import RekordboxAgentRegistry

from trackchat.core.keys import parse_key
from trackchat.core.smart import months_ago
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import processes
from trackchat.models.query import TrackQuery
from trackchat.runtime import Runtime
from trackchat.server import build_server
from trackchat.tools.search import get_track, search_tracks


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
def conn(library_dir: Path) -> Iterator[sqlite3.Connection]:
    c = sqlite3.connect(library_dir / "master.db")
    yield c
    c.close()


def live(manifest: dict[str, Any]) -> set[str]:
    return set(manifest["track_ids"]) - set(manifest["roles"]["soft_deleted"])


def all_ids(rt: Runtime, q: TrackQuery) -> list[str]:
    out: list[str] = []
    while True:
        page = search_tracks(rt, q.model_copy(update={"offset": len(out)}))
        out += [t.id for t in page.tracks]
        if len(out) >= page.total or not page.tracks:
            return out


def test_unfiltered_search_pages_over_live_tracks(rt: Runtime, manifest: dict[str, Any]) -> None:
    first = search_tracks(rt, TrackQuery())
    assert first.total == len(live(manifest))
    assert len(first.tracks) == min(50, first.total)  # NFR-04 page size
    assert first.query_echo == {"limit": 50}
    assert set(all_ids(rt, TrackQuery())) == live(manifest)


def test_page_size_from_config(rt: Runtime) -> None:
    (rt.data_dir / "config.toml").write_text("page_size = 7\n")
    page = search_tracks(rt, TrackQuery(limit=100))
    assert len(page.tracks) == 7 and page.query_echo["limit"] == 7


def test_tombstones_never_returned(rt: Runtime, manifest: dict[str, Any]) -> None:
    dead = manifest["roles"]["soft_deleted"]
    assert search_tracks(rt, TrackQuery(track_ids=dead)).total == 0
    with pytest.raises(PluginError) as info:
        get_track(rt, dead[0])
    assert info.value.code is ErrorCode.NOT_FOUND


def test_bpm_filter_matches_sql(rt: Runtime, conn: sqlite3.Connection) -> None:
    expected = {
        str(r[0])
        for r in conn.execute(
            "SELECT ID FROM djmdContent WHERE rb_local_deleted = 0 AND BPM BETWEEN 12000 AND 12800"
        )
    }
    assert set(all_ids(rt, TrackQuery(bpm_min=120, bpm_max=128))) == expected


def test_my_tag_filter(rt: Runtime, conn: sqlite3.Connection, manifest: dict[str, Any]) -> None:
    tag_id = manifest["song_my_tags"][0]["my_tag_id"]
    (name,) = conn.execute("SELECT Name FROM djmdMyTag WHERE ID = ?", (tag_id,)).fetchone()
    tagged = {r["content_id"] for r in manifest["song_my_tags"] if r["my_tag_id"] == tag_id}
    assert set(all_ids(rt, TrackQuery(my_tags_any=[name]))) == tagged
    with pytest.raises(PluginError) as info:
        search_tracks(rt, TrackQuery(my_tags_any=["no such tag 9f3a"]))
    assert info.value.code is ErrorCode.INVALID_INPUT


def test_smart_playlists_as_filters(rt: Runtime, manifest: dict[str, Any]) -> None:
    """Smart playlists match the same tracks pyrekordbox counted in the self-check."""
    checked = 0
    live = rt.library(rt.load_config()).index().playlists
    for pid, info in manifest["smart_playlists"].items():
        if info["matches_in_fixture"] and "stockDate" not in info["properties"] and pid in live:
            got = all_ids(rt, TrackQuery(in_playlists=[pid]))
            assert len(got) == info["matches_in_fixture"]
            checked += 1
    assert checked >= 2


def test_in_last_smart_playlists_are_evaluated(rt: Runtime, conn: sqlite3.Connection) -> None:
    """pyrekordbox crashes on IN_LAST (survey); the plugin evaluates those conditions itself."""
    rows = conn.execute(
        "SELECT ID, SmartList FROM djmdPlaylist WHERE Attribute = 4 AND rb_local_deleted = 0 "
        "AND SmartList LIKE '%Operator=\"6\"%'"
    ).fetchall()
    if not rows:
        pytest.skip("fixture has no IN_LAST smart playlist")
    live = {
        str(r[0]): r[1]
        for r in conn.execute("SELECT ID, StockDate FROM djmdContent WHERE rb_local_deleted = 0")
    }
    for pid, xml in rows:
        found = all_ids(rt, TrackQuery(in_playlists=[str(pid)], limit=200))
        assert set(found) <= set(live)
        conds = re.findall(r"<CONDITION [^>]*>", xml)
        m = re.search(r'ValueLeft="(\d+)"', conds[0])
        if len(conds) == 1 and 'PropertyName="stockDate"' in conds[0] and "month" in conds[0]:
            assert m
            cutoff = months_ago(date.today(), int(m.group(1)))
            expected = {t for t, d in live.items() if d and date.fromisoformat(d[:10]) >= cutoff}
            assert set(found) == expected


def test_regular_playlist_filter(rt: Runtime, conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        "SELECT sp.PlaylistID, sp.ContentID FROM djmdSongPlaylist sp "
        "JOIN djmdPlaylist p ON p.ID = sp.PlaylistID "
        "WHERE p.Attribute = 0 AND p.ID NOT IN ('100000', '200000')"
    ).fetchall()
    assert rows
    pid = rows[0][0]
    members = {str(c) for p, c in rows if p == pid}
    assert set(all_ids(rt, TrackQuery(in_playlists=[str(pid)]))) == members
    in_none = set(all_ids(rt, TrackQuery(not_in_any_playlist=True)))
    assert not in_none & {str(c) for _, c in rows}


def test_get_track_detail(rt: Runtime, manifest: dict[str, Any]) -> None:
    tagged = manifest["roles"]["my_tagged"][0]
    d = get_track(rt, tagged)
    assert d.id == tagged and d.my_tags
    with_cues = manifest["roles"]["cues"][0]
    assert get_track(rt, with_cues).hot_cue_count + get_track(rt, with_cues).memory_cue_count > 0
    hist = manifest["roles"]["history"][0]
    detail = get_track(rt, hist)
    assert detail.history_count > 0 and detail.last_played is not None
    in_pl = manifest["roles"]["in_playlist"][0]
    assert get_track(rt, in_pl).playlists


def test_every_key_row_parses(conn: sqlite3.Connection) -> None:
    """Contract (spec §12.2): djmdKey rows parse completely with core/keys.py."""
    for (name,) in conn.execute("SELECT ScaleName FROM djmdKey"):
        assert parse_key(name) is not None


def test_index_speed_and_tracker(rt: Runtime) -> None:
    idx = rt.library(rt.load_config()).index()
    # Fixed costs dominate on a small fixture, so scaling per track is noisy. The
    # NFR-03 benchmark is the full-library run recorded in spec §13 (T4).
    assert idx.build_seconds < 0.5
    assert RekordboxAgentRegistry.__update_sequence__ == []  # D-17: reads track nothing


def test_search_over_mcp(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            found = await client.call_tool(
                "search_tracks", {"query": {"keys": ["8A", "Am"], "limit": 3}}
            )
            bad = await client.call_tool("search_tracks", {"query": {"keys": ["H#"]}})
            missing = await client.call_tool("get_track", {"track_id": "0"})
            return found, bad, missing

    found, bad, missing = asyncio.run(go())
    assert not found.is_error
    assert found.structured_content["query_echo"]["keys"] == ["8A", "8A"]
    # The SDK prefixes "Error executing tool <name>: "; the code follows (survey).
    assert bad.is_error and ": INVALID_INPUT: unknown key" in bad.content[0].text
    assert missing.is_error and ": NOT_FOUND: " in missing.content[0].text
