"""core/filter.py and core/playlists.py on hand-built tracks (spec §7.1, §12.2)."""

from datetime import date

import pytest

from claude_rekordbox.core.filter import Resolved, search, sort_tracks
from claude_rekordbox.core.keys import parse_key
from claude_rekordbox.core.playlists import descendants, resolve_playlist
from claude_rekordbox.core.track import IndexedTrack, PlaylistInfo, normalise, playlist_paths
from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.models.query import SortSpec, TrackQuery


def track(tid: str, **kw: object) -> IndexedTrack:
    return IndexedTrack(id=tid, **kw).with_search_fields()  # type: ignore[arg-type]


TRACKS = [
    track(
        "1",
        title="Café Nights (Original Mix)",
        artist="Ana",
        genre="Deep House",
        bpm=122.0,
        key=parse_key("8A"),
        rating=4,
        colour="Red",
        my_tags=("Warmup", "Vocal"),
        playlist_ids=("p1",),
        format="flac",
        analysed=True,
        added=date(2026, 3, 1),
        play_count=0,
        length_s=400,
    ),
    track(
        "2",
        title="Steel",
        artist="Bo",
        genre="Techno",
        bpm=132.0,
        key=parse_key("9A"),
        rating=2,
        my_tags=("Peak",),
        format="mp3",
        analysed=True,
        added=date(2025, 6, 1),
        play_count=5,
        length_s=300,
    ),
    track(
        "3",
        title="Half Time",
        artist="ana",
        genre="Breaks",
        bpm=64.0,
        key=parse_key("3B"),
        format="wav",
        added=date(2026, 1, 10),
        play_count=1,
        length_s=200,
        comment="nice break",
    ),
    track("4", title="", artist="", bpm=None, key=None, format="unknown"),
]


def ids(q: TrackQuery, r: Resolved | None = None) -> list[str]:
    return [t.id for t in search(TRACKS, q, r)]


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        (TrackQuery(), ["1", "3", "2", "4"]),  # artist, title; blanks last
        (TrackQuery(text="cafe nights"), ["1"]),
        (TrackQuery(text="nice"), ["3"]),  # comment is searched
        (TrackQuery(artist=["ANA"]), ["1", "3"]),
        (TrackQuery(genre=["house", "techno"]), ["1", "2"]),
        (TrackQuery(bpm_min=120, bpm_max=125), ["1"]),
        (TrackQuery(bpm_min=125, bpm_max=135, bpm_include_half_double=True), ["3", "2"]),
        (TrackQuery(keys=["Am"]), ["1"]),
        (TrackQuery(keys=["8a", "Db"]), ["1", "3"]),
        (TrackQuery(compatible_with_key="8B"), ["1"]),
        (TrackQuery(compatible_with_key="Am"), ["1", "2"]),
        (TrackQuery(rating_min=3), ["1"]),
        (TrackQuery(rating_max=2), ["3", "2", "4"]),
        (TrackQuery(colours=["red"]), ["1"]),
        (TrackQuery(my_tags_all=["warmup", "VOCAL"]), ["1"]),
        (TrackQuery(my_tags_any=["peak", "vocal"]), ["1", "2"]),
        (TrackQuery(my_tags_none=["Peak"]), ["1", "3", "4"]),
        (TrackQuery(not_in_any_playlist=True), ["3", "2", "4"]),
        (TrackQuery(formats=["flac", "wav"]), ["1", "3"]),
        (TrackQuery(analysed=False), ["3", "4"]),
        (TrackQuery(added_after=date(2026, 1, 10)), ["1", "3"]),
        (TrackQuery(added_before=date(2025, 12, 31)), ["2"]),
        (TrackQuery(play_count_max=0), ["1", "4"]),
        (TrackQuery(play_count_min=1, play_count_max=1), ["3"]),
        (TrackQuery(length_min_s=250, length_max_s=350), ["2"]),
        (TrackQuery(track_ids=["2", "3"]), ["3", "2"]),
        (TrackQuery(exclude_track_ids=["1", "4"]), ["3", "2"]),
    ],
)
def test_filters(q: TrackQuery, expected: list[str]) -> None:
    assert ids(q) == expected


def test_playlist_members() -> None:
    assert ids(TrackQuery(), Resolved(frozenset({"2", "4"}))) == ["2", "4"]


def test_bad_key_is_invalid_input() -> None:
    with pytest.raises(PluginError) as info:
        ids(TrackQuery(keys=["H#"]))
    assert info.value.code is ErrorCode.INVALID_INPUT


def test_sorting() -> None:
    by_bpm = sort_tracks(list(TRACKS), [SortSpec(key="bpm", order="desc")])
    assert [t.id for t in by_bpm] == ["2", "1", "3", "4"]  # missing last even when desc
    by_key = sort_tracks(list(TRACKS), [SortSpec(key="key")])
    assert [t.id for t in by_key] == ["3", "1", "2", "4"]
    multi = sort_tracks(list(TRACKS), [SortSpec(key="artist"), SortSpec(key="bpm")])
    assert [t.id for t in multi] == ["3", "1", "2", "4"]


def test_normalise() -> None:
    assert normalise("  Ünïcode   Ça ") == "unicode ca"
    assert normalise(None) == ""


PLAYLISTS = {
    "f1": PlaylistInfo("f1", "Sets", "root", "folder", 1),
    "f2": PlaylistInfo("f2", "Club", "f1", "folder", 1),
    "p1": PlaylistInfo("p1", "Warmup", "f2", "playlist", 1),
    "p2": PlaylistInfo("p2", "Warmup", "root", "playlist", 2),
    "p3": PlaylistInfo("p3", "Peak Time", "f1", "smart", 2),
}
PATHS = playlist_paths(PLAYLISTS)
CHILDREN = {"root": ["f1", "p2"], "f1": ["f2", "p3"], "f2": ["p1"]}


def test_paths() -> None:
    assert PATHS["p1"] == "Sets/Club/Warmup"
    assert PATHS["p2"] == "Warmup"


def test_resolve_playlist() -> None:
    assert resolve_playlist("Sets/Club/Warmup", PLAYLISTS, PATHS).id == "p1"
    assert resolve_playlist("sets/club/warmup", PLAYLISTS, PATHS).id == "p1"
    assert resolve_playlist("peak time", PLAYLISTS, PATHS).id == "p3"
    assert resolve_playlist("p2", PLAYLISTS, PATHS).id == "p2"
    assert resolve_playlist("Warmup", PLAYLISTS, PATHS).id == "p2"  # exact path wins
    with pytest.raises(PluginError) as info:
        resolve_playlist("warmup", PLAYLISTS, PATHS)
    assert info.value.code is ErrorCode.AMBIGUOUS_PLAYLIST
    assert "Sets/Club/Warmup" in info.value.message
    with pytest.raises(PluginError) as info:
        resolve_playlist("Nope", PLAYLISTS, PATHS)
    assert info.value.code is ErrorCode.NOT_FOUND


def test_descendants() -> None:
    assert descendants("f1", CHILDREN) == ["f2", "p1", "p3"]
    assert descendants("p1", CHILDREN) == []
