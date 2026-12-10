"""imports/zips.py: inspecting and safely extracting downloaded zips (FR-90)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from trackchat.imports import zips


def make_zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


ALBUM = {
    "Album/01 One.mp3": b"a" * 100,
    "Album/02 Two.WAV": b"b" * 100,
    "Album/cover.jpg": b"jpg",
    "__MACOSX/Album/._01 One.mp3": b"junk",
    "Album/.DS_Store": b"junk",
    "../evil.mp3": b"x",
    "/abs/evil.mp3": b"x",
    "C:/win/evil.mp3": b"x",
}


def test_safe_paths() -> None:
    assert zips.safe_rel("a/b/c.mp3") == zips.PurePosixPath("a/b/c.mp3")
    assert zips.safe_rel("./a//b.mp3") == zips.PurePosixPath("a/b.mp3")
    assert zips.safe_rel("a\\b.mp3") == zips.PurePosixPath("a/b.mp3")
    for bad in ("../x.mp3", "a/../../x.mp3", "/x.mp3", "C:/x.mp3", "", "."):
        assert zips.safe_rel(bad) is None


def test_members_sort_audio_other_and_unsafe(tmp_path: Path) -> None:
    z = make_zip(tmp_path / "Album.zip", ALBUM)
    kinds = {m.name: m.kind for m in zips.members(z)}
    assert kinds == {
        "Album/01 One.mp3": "audio",
        "Album/02 Two.WAV": "audio",
        "Album/cover.jpg": "other",
        "../evil.mp3": "unsafe_path",
        "/abs/evil.mp3": "unsafe_path",
        "C:/win/evil.mp3": "unsafe_path",
    }


def test_extract_only_audio_into_a_new_folder(tmp_path: Path) -> None:
    z = make_zip(tmp_path / "Album.zip", ALBUM)
    folder = zips.target_folder(tmp_path / "imports", z)
    assert folder == tmp_path / "imports" / "Album"
    written = zips.extract_audio(z, folder)
    assert sorted(p.relative_to(folder).as_posix() for p in written) == [
        "Album/01 One.mp3",
        "Album/02 Two.WAV",
    ]
    assert (folder / "Album" / "01 One.mp3").read_bytes() == b"a" * 100
    assert not list(tmp_path.rglob("evil.mp3")) and not list(folder.rglob("*.part"))
    assert zips.target_folder(tmp_path / "imports", z) == tmp_path / "imports" / "Album 2"
    with pytest.raises(zips.ZipProblem, match="already exists"):
        zips.extract_audio(z, folder)


def test_refusals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(zips.ZipProblem, match="can't read"):
        zips.members(bad)
    art = make_zip(tmp_path / "art.zip", {"cover.jpg": b"x"})
    with pytest.raises(zips.ZipProblem, match="no audio"):
        zips.extract_audio(art, tmp_path / "out")
    many = make_zip(tmp_path / "many.zip", {f"{i}.mp3": b"x" for i in range(5)})
    monkeypatch.setattr(zips, "MAX_FILES", 4)
    with pytest.raises(zips.ZipProblem, match="limit is 4"):
        zips.members(many)
    monkeypatch.setattr(zips, "MAX_FILES", 2000)
    monkeypatch.setattr(zips, "MAX_TOTAL_BYTES", 3)
    with pytest.raises(zips.ZipProblem, match="unpacks to"):
        zips.members(many)
    monkeypatch.setattr(zips, "MAX_TOTAL_BYTES", 10**12)
    bomb = make_zip(tmp_path / "bomb.zip", {"big.wav": b"\0" * 200_000})
    monkeypatch.setattr(zips, "MIN_RATIO_CHECK_BYTES", 1000)
    with pytest.raises(zips.ZipProblem, match="refused"):
        zips.members(bomb)
