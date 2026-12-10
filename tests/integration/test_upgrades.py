"""find_upgrades, rank_artists, match_downloads, plan_upgrade_files (T37: FR-99 to FR-102).

The downloaded file is a generated WAV carrying a fixture track's artist and
title, read from the index at run time (FR-72: nothing is quoted here).
"""

from __future__ import annotations

import shutil
import sqlite3
import wave
from collections.abc import Iterator
from pathlib import Path

import pytest
from mutagen.id3 import TIT2, TPE1
from mutagen.wave import WAVE

from trackchat.core.upgrades import needs_upgrade
from trackchat.errors import ErrorCode, PluginError
from trackchat.models.upgrades import UpgradePair
from trackchat.runtime import Runtime
from trackchat.tools import safety
from trackchat.tools.upgrades import (
    find_upgrades,
    match_downloads,
    plan_upgrade_files,
    rank_artists,
)


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path, rekordbox_closed: None) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text("writes_enabled = true\nbulk_threshold = 1000\n")
    runtime = Runtime(data, db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


def test_find_upgrades_lists_only_lossy_tracks(rt: Runtime) -> None:
    idx = rt.library(rt.load_config()).index()
    for target in ("320", "lossless"):
        got = find_upgrades(rt, target)  # type: ignore[arg-type]
        assert got.total == sum(needs_upgrade(t, target) for t in idx.tracks)  # type: ignore[arg-type]
        assert all(c.search for c in got.tracks)
        assert len(got.tracks) <= got.limit
    assert find_upgrades(rt, "lossless").total >= find_upgrades(rt, "320").total


def test_rank_artists_pages_and_sorts(rt: Runtime) -> None:
    got = rank_artists(rt, limit=10)
    assert got.total > 0 and len(got.artists) <= 10
    plays = [a.plays for a in got.artists]
    assert plays == sorted(plays, reverse=True)
    assert all(len(a.owned) <= 5 and a.search == a.name for a in got.artists)
    assert rank_artists(rt, min_tracks=3).total <= got.total


def _wav_for(path: Path, artist: str, title: str, seconds: int) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * 8000 * seconds)
    f = WAVE(path)
    f.add_tags()
    assert f.tags is not None
    f.tags.add(TPE1(encoding=3, text=[artist]))
    f.tags.add(TIT2(encoding=3, text=[title]))
    f.save()
    return path


@pytest.mark.skipif(shutil.which("ffprobe") is None, reason="needs FFmpeg")
def test_download_matched_then_upgraded(rt: Runtime, library_dir: Path, tmp_path: Path) -> None:
    idx = rt.library(rt.load_config()).index()
    track = next(
        t
        for t in idx.tracks
        if t.format == "mp3" and t.artist and t.title and t.length_s > 30 and t.playlist_ids
    )
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    wav = _wav_for(downloads / "x.wav", track.artist, track.title, track.length_s)

    found = match_downloads(rt, [str(downloads)])
    assert found.totals == {"upgrade": 1}
    assert found.upgrade_pairs == [UpgradePair(track_id=track.id, path=str(wav))]

    plan = plan_upgrade_files(rt, found.upgrade_pairs)
    assert plan.kind == "upgrade" and plan.affected_count == 1
    assert any("old files stay" in w for w in plan.warnings)
    result = safety.apply_plan(rt, plan.token)
    assert result.applied == 1

    con = sqlite3.connect(library_dir / "master.db")
    try:
        row = con.execute(
            "SELECT FolderPath, FileType FROM djmdContent WHERE ID = ?", (track.id,)
        ).fetchone()
    finally:
        con.close()
    assert row == (str(wav), 11)  # 11: WAV
    after = rt.library(rt.load_config()).index().by_id[track.id]
    assert set(after.playlist_ids) == set(track.playlist_ids)


def test_plan_refuses_bad_input(rt: Runtime, tmp_path: Path) -> None:
    with pytest.raises(PluginError) as e:
        plan_upgrade_files(rt, [UpgradePair(track_id="nope", path=str(tmp_path))])
    assert e.value.code is ErrorCode.NOT_FOUND
    with pytest.raises(PluginError) as e:
        match_downloads(rt, [str(tmp_path)])
    assert e.value.code is ErrorCode.INVALID_INPUT
