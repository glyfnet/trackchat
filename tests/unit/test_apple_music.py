"""imports/apple_music.py and core/apple_match.py (FR-91, FR-92), with osascript faked."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from trackchat.core import apple_match
from trackchat.core.track import IndexedTrack
from trackchat.errors import ErrorCode, PluginError
from trackchat.imports import apple_music as am
from trackchat.imports.apple_music import MusicTrack


def runner(
    stdout: str = "", rc: int = 0, stderr: str = "", calls: list[list[str]] | None = None
) -> Any:
    def run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if calls is not None:
            calls.append(cmd)
        return subprocess.CompletedProcess(cmd, rc, stdout, stderr)

    return run


LIBRARY = {
    "id": ["A1", "B2"],
    "name": ["One", None],
    "artist": ["Artist", "B"],
    "album": ["", "Alb"],
    "duration": [300.4, 61.0],
    "kind": ["MPEG audio file", "MPEG-4 video file"],
    "location": ["/m/One.mp3", None],
    "added": ["2026-12-01T10:00:00.000Z", None],
}


def code(fn: Any, *args: Any, **kw: Any) -> ErrorCode:
    with pytest.raises(PluginError) as e:
        fn(*args, **kw)
    return e.value.code


def test_read_library() -> None:
    calls: list[list[str]] = []
    tracks = am.read_library("darwin", runner(json.dumps(LIBRARY), calls=calls))
    assert calls[0][:3] == ["osascript", "-l", "JavaScript"]
    assert tracks[0] == MusicTrack(
        "A1", "One", "Artist", "", 300, "MPEG audio file", "/m/One.mp3", "2026-12-01T10:00:00.000Z"
    )
    assert tracks[1].title == "" and tracks[1].path is None and tracks[1].is_video


def test_add_files_passes_paths_as_arguments() -> None:
    calls: list[list[str]] = []
    out = json.dumps(
        [
            {"path": "/a.mp3", "ok": True, "id": "X", "location": "/Music/a.mp3"},
            {"path": "/b.mp3", "ok": False, "error": "Error: bad"},
        ]
    )
    added = am.add_files(["/a.mp3", "/b.mp3"], "darwin", runner(out, calls=calls))
    assert calls[0][-2:] == ["/a.mp3", "/b.mp3"]
    assert added[0].ok and added[0].location == "/Music/a.mp3"
    assert not added[1].ok and added[1].error == "Error: bad"
    assert am.add_files([], "darwin", runner()) == []


def test_errors() -> None:
    assert code(am.read_library, "win32", runner()) == ErrorCode.APPLE_MUSIC_UNAVAILABLE
    denied = runner(rc=1, stderr="execution error: Not authorized to send Apple events (-1743)")
    with pytest.raises(PluginError, match="Automation"):
        am.read_library("darwin", denied)
    assert (
        code(am.read_library, "darwin", runner(rc=1, stderr="boom"))
        == ErrorCode.APPLE_MUSIC_UNAVAILABLE
    )
    assert code(am.read_library, "darwin", runner("not json")) == ErrorCode.INTERNAL

    def slow(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd, 1)

    def missing(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("osascript")

    assert code(am.read_library, "darwin", slow) == ErrorCode.APPLE_MUSIC_UNAVAILABLE
    assert code(am.read_library, "darwin", missing) == ErrorCode.APPLE_MUSIC_UNAVAILABLE


def music(id: str, **kw: object) -> MusicTrack:
    base: dict[str, object] = {
        "id": id,
        "title": f"Title {id}",
        "artist": "Artist",
        "album": "",
        "length_s": 300,
        "kind": "MPEG audio file",
        "path": f"/Music/{id}.mp3",
        "added": None,
    }
    base.update(kw)
    return MusicTrack(**base)  # type: ignore[arg-type]


def rb(id: str, **kw: object) -> IndexedTrack:
    base: dict[str, object] = {
        "artist": "Artist",
        "title": f"Title {id}",
        "length_s": 300,
        "path": f"/Music/{id}.mp3",
    }
    base.update(kw)
    return IndexedTrack(id=id, **base)  # type: ignore[arg-type]


def test_matching() -> None:
    tracks = [
        music("1", path="/MUSIC/Cafe\u0301 1.mp3"),
        music("2"),
        music("3"),
        music("4", kind="MPEG-4 video file"),
        music("5", path=None),
        music("6", title=""),
    ]
    lib = [
        rb("a", path="/music/caf\u00e9 1.mp3"),
        rb("b", title="Title 2", path="/elsewhere/2.mp3", length_s=301),
        rb("c", title="Title 3", path="/elsewhere/3.mp3", length_s=320),
        rb("d", title="", path="/x.mp3"),
    ]
    got = {m.track.id: (m.status, m.rekordbox_id) for m in apple_match.match(tracks, lib)}
    assert got == {
        "1": ("same_file", "a"),
        "2": ("other_copy", "b"),
        "3": ("not_in_rekordbox", None),
        "4": ("video", None),
        "5": ("no_file", None),
        "6": ("not_in_rekordbox", None),
    }
