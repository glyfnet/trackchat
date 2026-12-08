"""plan_convert (T18: FR-45, D-19).

FFmpeg isn't required for most of these: a dry run only checks that it is
installed, so that check is patched out. Nothing converts a fixture file:
their paths may name the maintainer's real audio.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
import rekordbox_edit.api._convert as rbe_convert
import rekordbox_edit.utils as rbe_utils
from rekordbox_edit.errors import ConvertAborted

from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library.writes import map_upstream
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.tools import safety
from claude_rekordbox.tools.collection import plan_convert, plan_import


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path, rekordbox_closed: None) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text("writes_enabled = true\nbulk_threshold = 1000\n")
    runtime = Runtime(data, db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


@pytest.fixture
def fake_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rbe_convert, "require_ffmpeg", lambda: None)


def test_missing_ffmpeg_is_a_clear_error(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rbe_utils, "ffmpeg_in_path", lambda: False)
    tid = rt.library(rt.load_config()).index().tracks[0].id
    with pytest.raises(PluginError) as e:
        plan_convert(rt, "aiff", track_ids=[tid])
    assert e.value.code is ErrorCode.FFMPEG_MISSING


def test_plan_skips_tracks_already_in_the_format(rt: Runtime, fake_ffmpeg: None) -> None:
    idx = rt.library(rt.load_config()).index()
    by_format: dict[str, list[str]] = {}
    for t in idx.tracks:
        by_format.setdefault(t.format, []).append(t.id)
    ids = [ts[0] for ts in by_format.values()]
    p = plan_convert(rt, "aiff", track_ids=ids)
    assert p.kind == "convert" and not p.needs_file_delete_confirmation
    assert p.affected_count + len(p.skipped) == len(ids)
    if "aiff" in by_format:
        aiff = by_format["aiff"][0]
        assert any(s.track_id == aiff and s.reason == "already_target_format" for s in p.skipped)
    assert all(str(c.after).startswith("AIFF ") for c in p.changes)
    if "mp3" in by_format:  # only lossless sources convert (survey)
        mp3 = by_format["mp3"][0]
        assert any(s.track_id == mp3 and s.reason == "unsupported_source_format" for s in p.skipped)
    assert any("next to the originals" in w for w in p.warnings)


def test_deleting_originals_needs_confirmation(rt: Runtime, fake_ffmpeg: None) -> None:
    idx = rt.library(rt.load_config()).index()
    tid = next((t.id for t in idx.tracks if t.format in ("wav", "flac", "alac")), None)
    if tid is None:
        pytest.skip("no convertible track")
    p = plan_convert(rt, "aiff", track_ids=[tid], delete_originals="all")
    if p.affected_count == 0:
        pytest.skip("the track was skipped (output exists or unsupported)")
    assert p.needs_file_delete_confirmation
    with pytest.raises(PluginError) as e:
        safety.apply_plan(rt, p.token)  # never confirmed: nothing is touched
    assert e.value.code is ErrorCode.CONFIRMATION_REQUIRED


def test_invalid_format(rt: Runtime, fake_ffmpeg: None) -> None:
    tid = rt.library(rt.load_config()).index().tracks[0].id
    with pytest.raises(PluginError) as e:
        plan_convert(rt, "ogg", track_ids=[tid])
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_convert_aborted_maps_to_write_failed() -> None:
    exc = ConvertAborted("encoder died", failed_path="/x.flac", converted=2, not_attempted=3)
    mapped = map_upstream(exc)
    assert mapped is not None and mapped.code is ErrorCode.WRITE_FAILED
    assert "2 file(s) were already converted" in mapped.message


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs FFmpeg")
def test_convert_a_generated_file(rt: Runtime, tmp_path: Path) -> None:
    import wave

    song = tmp_path / "crate" / "plugin-convert.wav"
    song.parent.mkdir()
    with wave.open(str(song), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\0\0\0\0" * 44100)
    safety.apply_plan(rt, plan_import(rt, [str(song)]).token)
    idx = rt.library(rt.load_config()).index()
    tid = next(t.id for t in idx.tracks if t.path.endswith("plugin-convert.wav"))
    p = plan_convert(rt, "aiff", track_ids=[tid])
    assert p.affected_count == 1
    safety.apply_plan(rt, p.token)
    after = rt.library(rt.load_config()).index().by_id[tid]
    assert after.path.endswith(".aiff") and Path(after.path).is_file() and song.is_file()
