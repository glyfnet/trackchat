"""core/upgrades.py and imports/audio_files.py (FR-99 to FR-101)."""

from __future__ import annotations

import wave
from pathlib import Path

from mutagen.id3 import TIT2, TPE1
from mutagen.wave import WAVE

from trackchat.core.track import IndexedTrack
from trackchat.core.upgrades import (
    artists,
    match_downloads,
    search_phrase,
    song_key,
    split_artists,
    upgrade_candidates,
)
from trackchat.imports import audio_files


def t(id: str = "1", **kw: object) -> IndexedTrack:
    return IndexedTrack(id=id, **kw)  # type: ignore[arg-type]


def test_split_artists() -> None:
    assert split_artists("A, B feat. C") == ["A", "B", "C"]
    assert split_artists("Above & Beyond") == ["Above & Beyond"]
    assert split_artists("X vs. Y") == ["X", "Y"]
    assert split_artists("Ft Lauderdale") == ["Ft Lauderdale"]
    assert split_artists("Various Artists") == []


def test_song_key_ignores_credit_order_feat_and_mix_tags() -> None:
    a = song_key(t(artist="B, A", title="Song (Original Mix)"))
    b = song_key(t(artist="A feat. B", title="Song (feat. Z) [Extended Mix]"))
    assert a == b == "a + b - song"
    assert song_key(t(artist="A", title="Song (Dub Mix)")) != a
    assert song_key(t(artist="", title="x")) is None


def test_upgrade_candidates_rank_and_target() -> None:
    lib = [
        t("1", format="mp3", bitrate=192, play_count=1),
        t("2", format="mp3", bitrate=128, play_count=10),
        t("3", format="mp3", bitrate=320, play_count=50),
        t("4", format="flac", bitrate=0, play_count=99),
        t("5", format="m4a", bitrate=900),  # ALAC
        t("6", format="mp3", bitrate=256, playlist_ids=("p", "q"), rating=5),
    ]
    assert [c.track.id for c in upgrade_candidates(lib, "320")] == ["6", "2", "1"]
    assert [c.track.id for c in upgrade_candidates(lib, "lossless")] == ["3", "6", "2", "1"]


def test_artists_merge_spellings_and_sort() -> None:
    lib = [
        t("1", artist="Bob", play_count=5, rating=5, release_year=2020),
        t("2", artist="bob, Ann", play_count=1),
        t("3", artist="Bob", remixer="Cy", release_year=2024),
    ]
    found = artists(lib)
    assert [(a.name, len(a.tracks), a.plays) for a in found] == [
        ("Bob", 3, 6),
        ("Ann", 1, 1),
        ("Cy", 1, 0),
    ]
    assert found[0].rated == 1 and found[0].newest_year == 2024
    assert [a.name for a in artists(lib, include_remixers=False)] == ["Bob", "Ann"]
    assert artists(lib, sort="newest")[0].name == "Bob"
    assert search_phrase(t(artist=" A ", title="B ")) == "A B"


def test_match_downloads_statuses() -> None:
    lib = [
        t("1", artist="A", title="One", format="mp3", bitrate=128, length_s=300),
        t("2", artist="A", title="One", format="mp3", bitrate=320, length_s=300),
        t("3", artist="A", title="Two", format="flac", length_s=200),
        t("4", artist="A", title="Three", format="mp3", bitrate=320, length_s=180),
    ]
    files = [
        t("", artist="A", title="One (Original Mix)", format="wav", length_s=301),
        t("", artist="A", title="Two", format="mp3", bitrate=320, length_s=200),
        t("", artist="A", title="Three", format="flac", length_s=360),
        t("", artist="A", title="Four", format="flac", length_s=1),
        t("", artist="Z", title="Four", format="flac", length_s=1),
        t("", artist="", title="", format="flac"),
    ]
    got = match_downloads(files, lib)
    assert [m.status for m in got] == [
        "upgrade",
        "same_or_worse",
        "other_version",
        "new_known_artist",
        "new",
        "unreadable",
    ]
    assert got[0].track is not None and got[0].track.id == "1"  # the worst copy
    assert [v.id for v in got[2].versions] == ["4"]


def _wav(path: Path, seconds: float = 2) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * int(8000 * seconds))
    return path


def test_read_tags_and_name_fallback(tmp_path: Path) -> None:
    tagged = _wav(tmp_path / "x.wav", 3)
    f = WAVE(tagged)
    f.add_tags()
    assert f.tags is not None
    f.tags.add(TPE1(encoding=3, text=["Tag Artist"]))
    f.tags.add(TIT2(encoding=3, text=["Tag Title"]))
    f.save()
    got = audio_files.read(tagged)
    assert (got.artist, got.title) == ("Tag Artist", "Tag Title")
    assert (got.format, got.length_s) == ("wav", 3)

    named = audio_files.read(_wav(tmp_path / "Some_Artist - A Song (Extended Mix).wav"))
    assert (named.artist, named.title) == ("Some Artist", "A Song (Extended Mix)")

    junk = tmp_path / "Who - What.mp3"
    junk.write_bytes(b"not audio")
    bad = audio_files.read(junk)
    assert (bad.artist, bad.title, bad.format) == ("Who", "What", "mp3")


def test_audio_paths(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    a = _wav(tmp_path / "a.wav")
    b = _wav(tmp_path / "sub" / "b.wav")
    (tmp_path / "cover.jpg").write_bytes(b"")
    (tmp_path / "._a.wav").write_bytes(b"")
    assert audio_files.audio_paths([tmp_path], recurse=False) == [a]
    assert audio_files.audio_paths([tmp_path, a], recurse=True) == [a, b]
