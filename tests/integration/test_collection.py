"""plan_relink, plan_remove_tracks, plan_import (T16: FR-25, FR-43, FR-44, D-19).

The fixture's paths may name real files on this machine, so no test here
deletes audio: removal runs without delete_files, and delete_files is only
checked for its confirmation gate.
"""

from __future__ import annotations

import sqlite3
import wave
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library.index import LibraryIndex
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.safety.backup import load_meta
from claude_rekordbox.tools import safety
from claude_rekordbox.tools.collection import plan_import, plan_relink, plan_remove_tracks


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


def row(library_dir: Path, sql: str, *args: object) -> tuple[Any, ...] | None:
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        return conn.execute(sql, args).fetchone()
    finally:
        conn.close()


def make_share(library_dir: Path, track_id: str) -> list[Path]:
    """Stand-in ANLZ and artwork files where the track's row says they are."""
    got = row(
        library_dir, "SELECT AnalysisDataPath, ImagePath FROM djmdContent WHERE ID = ?", track_id
    )
    assert got is not None
    analysis, image = got
    share = library_dir / "share"
    made = []
    if analysis:
        anlz = share / analysis.strip("/\\")
        anlz.parent.mkdir(parents=True, exist_ok=True)
        for suffix in (".DAT", ".EXT"):
            p = anlz.with_suffix(suffix)
            p.write_bytes(b"anlz " + suffix.encode())
            made.append(p)
    if image:
        art = share / image.strip("/\\")
        art.parent.mkdir(parents=True, exist_ok=True)
        for p in (art, art.with_name(f"{art.stem}_m{art.suffix}")):
            p.write_bytes(b"art")
            made.append(p)
    return made


def wav(path: Path, seconds: float = 1.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * int(8000 * seconds))
    return path


def test_remove_backs_up_share_files_and_restores(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    tid = (
        next(t.id for t in idx.tracks if t.playlist_ids)
        if any(t.playlist_ids for t in idx.tracks)
        else idx.tracks[0].id
    )
    share = make_share(library_dir, tid)
    p = plan_remove_tracks(rt, [tid])
    assert p.kind == "remove" and p.affected_count == 1
    assert p.backs_up_share_files is bool(share)
    assert not p.needs_file_delete_confirmation
    result = safety.apply_plan(rt, p.token)
    assert row(library_dir, "SELECT ID FROM djmdContent WHERE ID = ?", tid) is None
    assert row(library_dir, "SELECT COUNT(*) FROM djmdSongPlaylist WHERE ContentID = ?", tid) == (
        0,
    )
    assert not any(f.exists() for f in share)  # RBE deleted the ANLZ files and artwork
    meta = load_meta(rt.data_dir, result.backup_id)
    assert len(meta["share_files"]) == len(share)

    back = safety.plan_restore(rt, result.backup_id)
    safety.apply_plan(rt, back.token, confirm_count=back.affected_count)
    assert row(library_dir, "SELECT ID FROM djmdContent WHERE ID = ?", tid) == (tid,)
    assert all(f.read_bytes() for f in share)


def test_delete_files_needs_its_own_confirmation(rt: Runtime) -> None:
    tid = index(rt).tracks[0].id
    p = plan_remove_tracks(rt, [tid], delete_files=True)
    assert p.needs_file_delete_confirmation
    assert any("can't be undone" in w for w in p.warnings)
    with pytest.raises(PluginError) as e:
        safety.apply_plan(rt, p.token)  # no confirm_delete_files: nothing happens
    assert e.value.code is ErrorCode.CONFIRMATION_REQUIRED


def test_relink_missing_is_skipped_unless_allowed(
    rt: Runtime, library_dir: Path, tmp_path: Path
) -> None:
    t = next(t for t in index(rt).tracks if t.path)
    folder = t.path.replace("\\", "/").rsplit("/", 1)[0]
    new_folder = (tmp_path / "moved").as_posix()
    p = plan_relink(rt, folder, new_folder, track_ids=[t.id])
    assert p.affected_count == 0 and [s.reason for s in p.skipped] == ["file_not_found"]
    assert any("allow_missing" in w for w in p.warnings)
    p = plan_relink(rt, folder, new_folder, track_ids=[t.id], allow_missing=True)
    assert p.affected_count == 1 and p.changes[0].after.startswith(new_folder)
    safety.apply_plan(rt, p.token)
    got = row(library_dir, "SELECT FolderPath FROM djmdContent WHERE ID = ?", t.id)
    assert got is not None and got[0].startswith(new_folder)


def test_relink_to_identical_file(rt: Runtime, library_dir: Path, tmp_path: Path) -> None:
    """A file of the stored size needs no ffprobe, so this runs without FFmpeg."""
    t = next(t for t in index(rt).tracks if t.path)
    size = row(library_dir, "SELECT FileSize FROM djmdContent WHERE ID = ?", t.id)
    assert size is not None and size[0]
    folder, name = t.path.replace("\\", "/").rsplit("/", 1)
    target = tmp_path / "drive" / name
    target.parent.mkdir(parents=True)
    target.write_bytes(b"\0" * int(size[0]))
    share = make_share(library_dir, t.id)
    p = plan_relink(rt, folder, target.parent.as_posix(), track_ids=[t.id])
    assert p.affected_count == 1 and p.backs_up_share_files is bool(share)
    safety.apply_plan(rt, p.token)
    assert index(rt).by_id[t.id].path.replace("\\", "/") == target.as_posix()


def test_import_file_into_playlist(rt: Runtime, library_dir: Path, tmp_path: Path) -> None:
    idx = index(rt)
    names = [pl.name for pl in idx.playlists.values() if pl.kind == "playlist"]
    target = next(
        (p for p in idx.playlists.values() if p.kind == "playlist" and names.count(p.name) == 1),
        None,
    )
    if target is None:
        pytest.skip("no uniquely named playlist")
    before = len(idx.playlist_tracks.get(target.id, []))
    song = wav(tmp_path / "in" / "plugin-import.wav")
    p = plan_import(rt, [str(song)], playlist=idx.paths[target.id])
    assert p.kind == "import" and p.affected_count == 1
    safety.apply_plan(rt, p.token)
    after = index(rt)
    new = [t for t in after.tracks if t.path.endswith("plugin-import.wav")]
    assert len(new) == 1
    assert after.playlist_tracks[target.id][before:] == [new[0].id]
    again = plan_import(rt, [str(song)])
    assert again.affected_count == 0 and {s.reason for s in again.skipped} == {"already_exists"}


def test_import_folder_needs_recurse(rt: Runtime, tmp_path: Path) -> None:
    folder = tmp_path / "crate"
    wav(folder / "a.wav")
    wav(folder / "sub" / "b.wav")
    with pytest.raises(PluginError) as e:
        plan_import(rt, [str(folder)])
    assert e.value.code is ErrorCode.INVALID_INPUT and "recurse" in e.value.message
    p = plan_import(rt, [str(folder)], recurse=True)
    assert p.affected_count == 2
    with pytest.raises(PluginError) as e:
        plan_import(rt, [str(tmp_path / "nope.wav")])
    assert e.value.code is ErrorCode.NOT_FOUND
