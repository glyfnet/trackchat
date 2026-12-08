"""core/duplicates.py and core/stats.py (spec §9.4, FR-16, FR-41, FR-42)."""

from __future__ import annotations

from datetime import date

from claude_rekordbox.core.duplicates import (
    duplicate_groups,
    duplicate_key,
    path_key,
    untagged_reasons,
)
from claude_rekordbox.core.keys import parse_key
from claude_rekordbox.core.stats import added_recently, bpm_bucket, counts, never_played
from claude_rekordbox.core.track import IndexedTrack


def t(tid: str, **kw: object) -> IndexedTrack:
    return IndexedTrack(id=tid, **kw)  # type: ignore[arg-type]


def test_duplicate_key() -> None:
    a = t("1", artist="Café  Ana", title="Night (Original Mix)")
    assert duplicate_key(a) == "cafe ana - night"
    assert duplicate_key(a, strict=True) == "cafe ana - night (original mix)"
    assert duplicate_key(t("2", artist="", title="x")) is None


def test_path_key() -> None:
    assert path_key("C:\\Music\\A.mp3") == path_key("c:/music/a.MP3")
    assert path_key("/Music/A.mp3") != path_key("/music/a.mp3")
    assert path_key("/Music/./A.mp3") == "/Music/A.mp3"
    assert path_key("") is None


def test_groups_same_file_before_same_name() -> None:
    tracks = [
        t("1", artist="Ana", title="Night", path="/m/a.mp3"),
        t("2", artist="Ana", title="Night", path="/m/a.mp3"),
        t("3", artist="Bo", title="Day (Extended Mix)", path="/m/b.mp3"),
        t("4", artist="bo", title="DAY", path="/m/c.flac"),
        t("5", artist="Bo", title="Day", path="/m/d.wav"),
        t("6", artist="Cy", title="Solo", path="/m/e.mp3"),
    ]
    groups = duplicate_groups(tracks)
    assert [(g.reason, [x.id for x in g.tracks]) for g in groups] == [
        ("same_name", ["3", "4", "5"]),
        ("same_file", ["1", "2"]),
    ]
    strict = duplicate_groups(tracks, strict=True)
    assert [[x.id for x in g.tracks] for g in strict if g.reason == "same_name"] == [["4", "5"]]


def test_untagged_reasons() -> None:
    assert (
        untagged_reasons(
            t("1", artist="A", genre="G", bpm=120.0, key=parse_key("8A"), analysed=True)
        )
        == []
    )
    assert untagged_reasons(t("2")) == ["no_artist", "no_genre", "no_bpm", "no_key", "not_analysed"]
    odd = t("3", artist="A", genre="G", bpm=120.0, key_name="weird", analysed=True)
    assert untagged_reasons(odd) == []  # a key the parser doesn't know is still a key


def test_stats() -> None:
    tracks = [
        t(
            "1",
            genre="House",
            bpm=122.4,
            key=parse_key("8A"),
            format="mp3",
            rating=3,
            play_count=0,
            added=date(2026, 12, 1),
        ),
        t("2", genre="", bpm=None, format="flac", rating=0, play_count=4, added=date(2026, 1, 1)),
    ]
    c = counts(tracks)
    assert c["genre"] == {"House": 1, "(none)": 1}
    assert c["bpm"] == {"120-124": 1, "none": 1}
    assert c["key"] == {"8A": 1, "(none)": 1}
    assert never_played(tracks) == 1
    assert added_recently(tracks, date(2026, 12, 8)) == 1
    assert bpm_bucket(125.0) == "125-129" and bpm_bucket(0) == "none"
