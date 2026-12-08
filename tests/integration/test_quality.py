"""check_quality and the replace_track playlist action (T26: FR-84).

Writes go to the temp copy of the fixture database only; no audio is touched.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter

from trackchat.errors import PluginError
from trackchat.library.index import LibraryIndex
from trackchat.models.playlist import PlaylistAction
from trackchat.runtime import Runtime
from trackchat.tools import quality as quality_tool
from trackchat.tools import safety
from trackchat.tools.playlist_change import plan_playlist_change
from trackchat.tools.quality import check_quality

ACTION: TypeAdapter[Any] = TypeAdapter(PlaylistAction)


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path, rekordbox_closed: None) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text(
        "writes_enabled = true\nbulk_threshold = 1000\npage_size = 200\n"
    )
    runtime = Runtime(data, db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


def index(rt: Runtime) -> LibraryIndex:
    return rt.library(rt.load_config()).index()


def plan(rt: Runtime, **action: Any) -> Any:
    return plan_playlist_change(rt, ACTION.validate_python(action))


def members(library_dir: Path, pid: str) -> list[tuple[str, int]]:
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        return [
            (str(c), int(n))
            for c, n in conn.execute(
                "SELECT ContentID, TrackNo FROM djmdSongPlaylist WHERE PlaylistID = ? "
                "AND rb_local_deleted = 0 ORDER BY TrackNo",
                (pid,),
            )
        ]
    finally:
        conn.close()


def new_playlist(rt: Runtime, library_dir: Path, name: str, ids: list[str]) -> str:
    safety.apply_plan(rt, plan(rt, action="create", name=name, track_ids=ids).token)
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        (pid,) = conn.execute(
            "SELECT ID FROM djmdPlaylist WHERE Name = ? AND rb_local_deleted = 0", (name,)
        ).fetchone()
    finally:
        conn.close()
    return str(pid)


def test_replace_track_keeps_position(rt: Runtime, library_dir: Path) -> None:
    a, b, c, d = list(index(rt).by_id)[:4]
    pid = new_playlist(rt, library_dir, "Plugin Swap Test", [a, b, c])
    p = plan(rt, action="replace_track", track_id=b, with_track_id=d, playlists=[pid])
    assert p.affected_count == 1 and "position 2" in p.changes[0].after
    assert any("stay with the old copy" in w for w in p.warnings)
    safety.apply_plan(rt, p.token)
    assert members(library_dir, pid) == [(a, 1), (d, 2), (c, 3)]
    # The new copy is already there: the old one is only removed.
    p = plan(rt, action="replace_track", track_id=a, with_track_id=c, playlists=[pid])
    assert "already there" in p.changes[0].after
    safety.apply_plan(rt, p.token)
    assert members(library_dir, pid) == [(d, 1), (c, 2)]


def test_replace_track_every_playlist_by_default(rt: Runtime, library_dir: Path) -> None:
    a, b, c = list(index(rt).by_id)[4:7]
    p1 = new_playlist(rt, library_dir, "Plugin Swap One", [a, b])
    p2 = new_playlist(rt, library_dir, "Plugin Swap Two", [b, a])
    holding = [p for p, ids in index(rt).playlist_tracks.items() if a in ids]
    p = plan(rt, action="replace_track", track_id=a, with_track_id=c)
    assert p.affected_count == len(holding)
    safety.apply_plan(rt, p.token)
    assert members(library_dir, p1) == [(c, 1), (b, 2)]
    assert members(library_dir, p2) == [(b, 1), (c, 2)]


def test_replace_track_errors(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    loose = next(t for t in idx.tracks if not t.playlist_ids)
    other = next(t for t in idx.tracks if t.id != loose.id)
    with pytest.raises(PluginError, match="no playlist"):
        plan(rt, action="replace_track", track_id=loose.id, with_track_id=other.id)
    with pytest.raises(PluginError, match="same"):
        plan(rt, action="replace_track", track_id=other.id, with_track_id=other.id)
    with pytest.raises(PluginError):
        plan(rt, action="replace_track", track_id="nope", with_track_id=other.id)


def test_check_quality_counts(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quality_tool, "_exists", lambda t: True)
    idx = index(rt)
    r = check_quality(rt, min_bitrate=2000)  # every lossy track with a bitrate is "low"
    lossy = [
        t for t in idx.tracks if t.format in {"mp3", "mp4", "m4a"} and t.bitrate and t.bitrate < 400
    ]
    assert r.low_quality == len(lossy) and r.checked_tracks == len(idx.tracks)
    assert r.with_better_copy == sum(1 for t in r.tracks if t.better_copies)
    fixable = [t.better_copies != [] for t in r.tracks]
    assert fixable == sorted(fixable, reverse=True)  # fixable first
    for item in r.tracks:
        for copy in item.better_copies:
            assert copy.id != item.track.id
    assert check_quality(rt, min_bitrate=32).low_quality == 0
    with pytest.raises(PluginError):
        check_quality(rt, min_bitrate=5)
