"""list_playlists, get_playlist_tracks, list_my_tags against the fixture (T6: FR-14, FR-23)."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from trackchat.errors import ErrorCode, PluginError
from trackchat.library import processes
from trackchat.runtime import Runtime
from trackchat.server import build_server
from trackchat.tools.playlists import get_playlist_tracks, list_my_tags, list_playlists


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


def live_playlist_rows(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        str(r[0]): r[1]
        for r in conn.execute(
            "SELECT ID, Attribute FROM djmdPlaylist WHERE rb_local_deleted = 0 "
            "AND ID NOT IN ('100000', '200000')"
        )
    }


def test_lists_every_live_playlist(rt: Runtime, conn: sqlite3.Connection) -> None:
    result = list_playlists(rt, limit=500)
    rows = live_playlist_rows(conn)
    assert result.total == len(rows)
    assert {p.id for p in result.playlists} == set(rows)
    kinds = {"playlist": 0, "folder": 1, "smart": 4}
    parents = {str(r[0]): str(r[1]) for r in conn.execute("SELECT ID, ParentID FROM djmdPlaylist")}
    for node in result.playlists:
        assert rows[node.id] == kinds[node.kind]
        assert node.path.endswith(node.name)
        ancestors, cur = 0, parents[node.id]
        while cur != "root":
            ancestors, cur = ancestors + 1, parents[cur]
        assert node.depth == ancestors  # names may contain "/", so not path.count("/")
        if node.kind == "smart":
            assert node.count is None
    dead = {
        str(r[0]) for r in conn.execute("SELECT ID FROM djmdPlaylist WHERE rb_local_deleted != 0")
    }
    assert not dead & {p.id for p in result.playlists}


def test_depth_paging_and_under_path(rt: Runtime) -> None:
    top = list_playlists(rt, depth=1, limit=500)
    assert all(p.depth == 0 for p in top.playlists)
    page = list_playlists(rt, offset=2, limit=3)
    assert len(page.playlists) <= 3 and page.offset == 2
    folders = [p for p in list_playlists(rt, limit=500).playlists if p.kind == "folder"]
    if folders and folders[0].count:
        inside = list_playlists(rt, under_path=folders[0].path, limit=500)
        assert inside.playlists and all(
            p.path.startswith(folders[0].path + "/") for p in inside.playlists
        )
    playlist = next(p for p in list_playlists(rt, limit=500).playlists if p.kind != "folder")
    with pytest.raises(PluginError) as info:
        list_playlists(rt, under_path=playlist.id)
    assert info.value.code is ErrorCode.INVALID_INPUT


def test_counting_smart_playlists(rt: Runtime, manifest: dict[str, Any]) -> None:
    counted = {p.id: p.count for p in list_playlists(rt, count_smart=True, limit=500).playlists}
    for pid, info in manifest["smart_playlists"].items():
        # None: an IN_LAST list, whose members change with the date (test_search checks it).
        if pid in counted and info["matches_in_fixture"] is not None:
            assert counted[pid] == info["matches_in_fixture"]


def test_playlist_tracks_in_order(rt: Runtime, conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        "SELECT sp.PlaylistID, sp.ContentID, sp.TrackNo FROM djmdSongPlaylist sp "
        "JOIN djmdPlaylist p ON p.ID = sp.PlaylistID "
        "WHERE p.Attribute = 0 AND p.ID NOT IN ('100000','200000') ORDER BY sp.TrackNo"
    ).fetchall()
    pid = str(rows[0][0])
    expected = [str(c) for p, c, _ in rows if str(p) == pid]
    page = get_playlist_tracks(rt, pid)
    assert [t.id for t in page.tracks] == expected
    assert page.query_echo["kind"] == "playlist"


def test_smart_playlist_tracks(rt: Runtime, manifest: dict[str, Any]) -> None:
    # Any smart playlist pyrekordbox could count during the self-check (spec §12.1).
    live = rt.library(rt.load_config()).index().playlists
    counted = [
        (k, v)
        for k, v in manifest["smart_playlists"].items()
        if v["matches_in_fixture"] and k in live
    ]
    if not counted:
        pytest.skip("fixture has no smart playlist with matches")
    pid, info = min(counted, key=lambda kv: (kv[1]["properties"] != ["bpm"], kv[0]))
    page = get_playlist_tracks(rt, pid, limit=500)
    assert page.total == info["matches_in_fixture"]
    dead = set(manifest["roles"]["soft_deleted"])
    assert not dead & {t.id for t in page.tracks}


def test_folder_has_no_tracks(rt: Runtime) -> None:
    folder = next(p for p in list_playlists(rt, limit=500).playlists if p.kind == "folder")
    with pytest.raises(PluginError) as info:
        get_playlist_tracks(rt, folder.id)
    assert info.value.code is ErrorCode.INVALID_INPUT


def test_my_tags_tree(rt: Runtime, manifest: dict[str, Any]) -> None:
    tree = list_my_tags(rt)
    sections = {t["id"] for t in manifest["my_tags"] if t["attribute"] == 1}
    tags = {t["id"] for t in manifest["my_tags"] if t["attribute"] == 0}
    assert {s.id for s in tree.sections} >= sections
    listed = {t.id: t.track_count for s in tree.sections for t in s.tags}
    assert set(listed) == tags
    for row in manifest["song_my_tags"]:
        assert listed[row["my_tag_id"]] >= 1


def test_over_mcp(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            a = await client.call_tool("list_playlists", {"depth": 1})
            b = await client.call_tool("list_my_tags", {})
            c = await client.call_tool("get_playlist_tracks", {"playlist": "no such list 7c1"})
            return a, b, c

    a, b, c = asyncio.run(go())
    assert not a.is_error and a.structured_content["total"] > 0
    assert not b.is_error and b.structured_content["sections"]
    assert c.is_error and ": NOT_FOUND: " in c.content[0].text
