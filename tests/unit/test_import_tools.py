"""tools/imports.py: zip and Apple Music tools, without a library (FR-90, FR-91)."""

from __future__ import annotations

import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from trackchat.errors import ErrorCode, PluginError
from trackchat.imports import apple_music as am
from trackchat.runtime import Runtime
from trackchat.tools import imports


@pytest.fixture
def rt(tmp_path: Path) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text(
        # A TOML literal string, so Windows backslashes aren't escapes.
        f"writes_enabled = true\nimport_folder = '{tmp_path / 'imports'}'\n"
    )
    runtime = Runtime(data, db_path=tmp_path / "none.db")
    yield runtime
    runtime.close()


@pytest.fixture
def album(tmp_path: Path) -> Path:
    z = tmp_path / "Album.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("01 One.mp3", b"a")
        zf.writestr("02 Two.flac", b"b")
        zf.writestr("cover.jpg", b"c")
        zf.writestr("../evil.mp3", b"d")
    return z


def code(fn: object, *args: object) -> ErrorCode:
    with pytest.raises(PluginError) as e:
        fn(*args)  # type: ignore[operator]
    return e.value.code


def test_inspect_then_extract(rt: Runtime, album: Path, tmp_path: Path) -> None:
    info = imports.inspect_zip(rt, str(album))
    assert (info.audio_count, info.other_count, info.unsafe_count) == (2, 1, 1)
    assert [e.kind for e in info.entries] == ["audio", "audio", "other", "unsafe_path"]
    assert info.target_folder == str(tmp_path / "imports" / "Album")
    done = imports.extract_zip(rt, str(album))
    assert done.folder == info.target_folder and len(done.files) == 2 and done.not_extracted == 2
    again = imports.extract_zip(rt, str(album))
    assert again.folder.endswith("Album 2")


def test_zip_errors(rt: Runtime, tmp_path: Path) -> None:
    assert code(imports.inspect_zip, rt, str(tmp_path / "nope.zip")) == ErrorCode.NOT_FOUND
    (tmp_path / "a.rar").write_bytes(b"x")
    assert code(imports.inspect_zip, rt, str(tmp_path / "a.rar")) == ErrorCode.INVALID_INPUT
    (tmp_path / "b.zip").write_bytes(b"x")
    assert code(imports.inspect_zip, rt, str(tmp_path / "b.zip")) == ErrorCode.INVALID_INPUT
    assert code(imports.extract_zip, rt, str(tmp_path / "b.zip")) == ErrorCode.INVALID_INPUT


def test_writes_off_refuses(tmp_path: Path, album: Path) -> None:
    data = tmp_path / "off"
    data.mkdir()
    runtime = Runtime(data, db_path=tmp_path / "none.db")
    try:
        assert code(imports.extract_zip, runtime, str(album)) == ErrorCode.WRITES_DISABLED
        assert code(imports.add_to_apple_music, runtime, ["/x.mp3"]) == ErrorCode.WRITES_DISABLED
        assert (
            imports.import_folder(runtime.load_config())
            == Path("~/Music/TrackChat Imports").expanduser()
        )
    finally:
        runtime.close()


def test_add_to_apple_music(rt: Runtime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    new, known, flac = tmp_path / "new.mp3", tmp_path / "Known.mp3", tmp_path / "x.flac"
    for f in (new, known, flac):
        f.write_bytes(b"x")
    library = [
        am.MusicTrack(
            "K", "Known", "A", "", 1, "MPEG audio file", str(tmp_path / "known.MP3"), None
        )
    ]
    sent: list[list[str]] = []

    def add(paths: list[str]) -> list[am.Added]:
        sent.append(list(paths))
        return [am.Added(p, True, "N", "/Music/Media/new.mp3") for p in paths]

    monkeypatch.setattr(am, "read_library", lambda: library)
    monkeypatch.setattr(am, "add_files", add)
    r = imports.add_to_apple_music(
        rt, [str(new), str(known), str(flac), str(tmp_path / "gone.mp3"), str(new)]
    )
    assert sent == [[str(new)]]
    assert [f.status for f in r.files] == [
        "added",
        "already_in_music",
        "unsupported_format",
        "missing_file",
    ]
    assert (r.added, r.already_in_music, r.not_added) == (1, 1, 2)
    assert r.import_paths == ["/Music/Media/new.mp3", str(tmp_path / "known.MP3")]

    monkeypatch.setattr(
        am, "add_files", lambda paths: [am.Added(p, False, error="nope") for p in paths]
    )
    r = imports.add_to_apple_music(rt, [str(new)])
    assert r.files[0].status == "failed" and r.import_paths == []
    assert code(imports.add_to_apple_music, rt, []) == ErrorCode.INVALID_INPUT
    assert (
        code(imports.add_to_apple_music, rt, [f"/{i}.mp3" for i in range(201)])
        == ErrorCode.INVALID_INPUT
    )
