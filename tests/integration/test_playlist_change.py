"""plan_playlist_change through apply_plan against the fixture (T9: FR-30 to FR-32, D-16).

Playlists are picked by structure from the index, never by name (FR-72).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter
from pyrekordbox import Rekordbox6Database
from pyrekordbox.db6.registry import RekordboxAgentRegistry

from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library.index import LibraryIndex
from claude_rekordbox.models.playlist import PlaylistAction
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.tools import safety
from claude_rekordbox.tools.playlist_change import plan_playlist_change

ACTION: TypeAdapter[Any] = TypeAdapter(PlaylistAction)


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path, rekordbox_closed: None) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text("writes_enabled = true\nbulk_threshold = 1000\n")
    runtime = Runtime(data, db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


def index(rt: Runtime) -> LibraryIndex:
    return rt.library(rt.load_config()).index()


def plan(rt: Runtime, **action: Any) -> Any:
    return plan_playlist_change(rt, ACTION.validate_python(action))


def rows(library_dir: Path, sql: str, *args: object) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        return list(conn.execute(sql, args))
    finally:
        conn.close()


def members(library_dir: Path, pid: str) -> list[tuple[str, int]]:
    return [
        (str(c), int(n))
        for c, n in rows(
            library_dir,
            "SELECT ContentID, TrackNo FROM djmdSongPlaylist WHERE PlaylistID = ? "
            "AND rb_local_deleted = 0 ORDER BY TrackNo",
            pid,
        )
    ]


def playlist_row(library_dir: Path, pid: str) -> tuple[Any, ...] | None:
    got = rows(library_dir, "SELECT Name, ParentID, Seq FROM djmdPlaylist WHERE ID = ?", pid)
    return got[0] if got else None


def in_xml(library_dir: Path, pid: str) -> bool:
    return f'Id="{int(pid):X}"' in (library_dir / "masterPlaylists6.xml").read_text("utf-8")


def contiguous(library_dir: Path, pid: str) -> bool:
    return [n for _, n in members(library_dir, pid)] == list(
        range(1, len(members(library_dir, pid)) + 1)
    )


def regular_with(idx: LibraryIndex, n: int) -> str:
    for pid, pl in idx.playlists.items():
        if pl.kind == "playlist" and len(set(idx.playlist_tracks.get(pid, []))) >= n:
            return pid
    pytest.skip(f"fixture has no playlist with {n}+ tracks")


def folder_with_children(idx: LibraryIndex) -> str:
    for pid, pl in idx.playlists.items():
        if pl.kind == "folder" and idx.children.get(pid):
            return pid
    pytest.skip("fixture has no non-empty folder")


def outside(idx: LibraryIndex, pid: str, n: int) -> list[str]:
    present = set(idx.playlist_tracks.get(pid, []))
    return [t for t in idx.by_id if t not in present][:n]


def test_create_playlist_with_tracks(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    parent = folder_with_children(idx)
    tracks = list(idx.by_id)[:3]
    p = plan(
        rt, action="create", name="Plugin Test", parent_path=idx.paths[parent], track_ids=tracks
    )
    assert p.kind == "playlist" and p.affected_count == 3
    assert RekordboxAgentRegistry.__update_sequence__ == []  # D-17: planning tracks nothing
    safety.apply_plan(rt, p.token)
    new = rows(library_dir, "SELECT ID FROM djmdPlaylist WHERE Name = 'Plugin Test'")
    assert len(new) == 1
    pid = str(new[0][0])
    assert playlist_row(library_dir, pid)[1] == parent  # type: ignore[index]
    assert [c for c, _ in members(library_dir, pid)] == tracks
    assert contiguous(library_dir, pid) and in_xml(library_dir, pid)
    assert RekordboxAgentRegistry.__update_sequence__ == []


def test_create_folder_warns_on_duplicate(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    top = idx.children["root"][0]
    p = plan(rt, action="create_folder", name=idx.playlists[top].name)
    assert any("already has" in w for w in p.warnings)
    safety.apply_plan(rt, p.token)
    attrs = rows(
        library_dir,
        "SELECT Attribute FROM djmdPlaylist WHERE Name = ? AND ParentID = 'root' "
        "AND rb_local_deleted = 0",
        idx.playlists[top].name,
    )
    assert (1,) in attrs and len(attrs) == 2


def test_add_tracks_at_position_and_skip_present(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    pid = regular_with(idx, 2)
    before = [c for c, _ in members(library_dir, pid)]
    new = outside(idx, pid, 2)
    p = plan(rt, action="add_tracks", playlist=pid, track_ids=[before[0], *new], position=2)
    assert p.affected_count == 2
    assert [(s.track_id, s.reason) for s in p.skipped] == [(before[0], "already_in_playlist")]
    safety.apply_plan(rt, p.token)
    after = [c for c, _ in members(library_dir, pid)]
    assert after == [before[0], *new, *before[1:]]
    assert contiguous(library_dir, pid)


def test_add_position_past_end(rt: Runtime) -> None:
    idx = index(rt)
    pid = regular_with(idx, 1)
    n = len(idx.playlist_tracks[pid])
    with pytest.raises(PluginError) as e:
        plan(rt, action="add_tracks", playlist=pid, track_ids=outside(idx, pid, 1), position=n + 2)
    assert e.value.code == ErrorCode.INVALID_INPUT


def test_remove_tracks_renumbers(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    pid = regular_with(idx, 3)
    before = [c for c, _ in members(library_dir, pid)]
    stranger = outside(idx, pid, 1)
    p = plan(rt, action="remove_tracks", playlist=pid, track_ids=[before[1], *stranger])
    assert p.affected_count == 1
    assert [s.reason for s in p.skipped] == ["not_in_playlist"]
    safety.apply_plan(rt, p.token)
    assert [c for c, _ in members(library_dir, pid)] == [t for t in before if t != before[1]]
    assert contiguous(library_dir, pid)
    live = rows(library_dir, "SELECT rb_local_deleted FROM djmdContent WHERE ID = ?", before[1])
    assert live == [(0,)]  # the track stays in the collection


def test_reorder(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    pid = regular_with(idx, 3)
    before = [c for c, _ in members(library_dir, pid)]
    want = list(reversed(before))
    p = plan(rt, action="reorder", playlist=pid, ordered_track_ids=want)
    assert all(c.field == "position" for c in p.changes)
    safety.apply_plan(rt, p.token)
    assert [c for c, _ in members(library_dir, pid)] == want
    assert contiguous(library_dir, pid)


def test_reorder_must_be_permutation(rt: Runtime) -> None:
    idx = index(rt)
    pid = regular_with(idx, 2)
    with pytest.raises(PluginError) as e:
        plan(rt, action="reorder", playlist=pid, ordered_track_ids=idx.playlist_tracks[pid][1:])
    assert e.value.code == ErrorCode.INVALID_INPUT


def test_rename(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    pid = regular_with(idx, 1)
    p = plan(rt, action="rename", playlist=idx.paths[pid], new_name="Renamed By Test")
    assert p.changes[0].before == idx.playlists[pid].name
    safety.apply_plan(rt, p.token)
    assert playlist_row(library_dir, pid)[0] == "Renamed By Test"  # type: ignore[index]


def test_move_into_folder(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    folder = folder_with_children(idx)
    pid = next(
        p for p, pl in idx.playlists.items() if pl.kind == "playlist" and pl.parent_id != folder
    )
    p = plan(rt, action="move", playlist=pid, new_parent_path=folder, position=1)
    safety.apply_plan(rt, p.token)
    _name, parent, seq = playlist_row(library_dir, pid)  # type: ignore[misc]
    assert parent == folder and seq == 1
    assert in_xml(library_dir, pid)


def test_move_into_itself_refused(rt: Runtime) -> None:
    idx = index(rt)
    folder = folder_with_children(idx)
    child = idx.children[folder][0]
    for target in (folder, child):
        if idx.playlists[target].kind != "folder":
            continue
        with pytest.raises(PluginError) as e:
            plan(rt, action="move", playlist=folder, new_parent_path=target)
        assert e.value.code == ErrorCode.INVALID_INPUT


def test_parent_must_be_folder(rt: Runtime) -> None:
    idx = index(rt)
    pid = regular_with(idx, 1)
    with pytest.raises(PluginError) as e:
        plan(rt, action="create", name="x", parent_path=pid)
    assert e.value.code == ErrorCode.INVALID_INPUT


def test_delete_folder_needs_recursive(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    folder = folder_with_children(idx)
    with pytest.raises(PluginError) as e:
        plan(rt, action="delete", playlist=folder)
    assert e.value.code == ErrorCode.CONFIRMATION_REQUIRED
    p = plan(rt, action="delete", playlist=folder, recursive=True)
    below = len(p.changes) - 1
    assert below >= 1 and p.affected_count == 1 + below
    safety.apply_plan(rt, p.token)
    assert playlist_row(library_dir, folder) is None or rows(
        library_dir, "SELECT rb_local_deleted FROM djmdPlaylist WHERE ID = ?", folder
    ) == [(1,)]
    assert not in_xml(library_dir, folder)


def test_one_commit_per_plan(
    rt: Runtime, library_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-16: a PRB plan commits exactly once, whatever the action does inside."""
    idx = index(rt)
    pid = regular_with(idx, 3)
    p = plan(rt, action="remove_tracks", playlist=pid, track_ids=idx.playlist_tracks[pid][:2])
    calls = []
    real = Rekordbox6Database.commit

    def counting(self: Rekordbox6Database, *a: Any, **k: Any) -> None:
        calls.append(1)
        real(self, *a, **k)

    monkeypatch.setattr(Rekordbox6Database, "commit", counting)
    safety.apply_plan(rt, p.token)
    assert len(calls) == 1
    assert RekordboxAgentRegistry.__update_sequence__ == []


def test_failed_plan_rolls_back(
    rt: Runtime, library_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    idx = index(rt)
    pid = regular_with(idx, 3)
    before = members(library_dir, pid)
    p = plan(rt, action="reorder", playlist=pid, ordered_track_ids=idx.playlist_tracks[pid][::-1])

    def boom(self: Rekordbox6Database, *a: Any, **k: Any) -> None:
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(Rekordbox6Database, "commit", boom)
    with pytest.raises(PluginError):
        safety.apply_plan(rt, p.token)
    assert members(library_dir, pid) == before
