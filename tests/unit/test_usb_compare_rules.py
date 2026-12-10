"""core/usb_compare.py and device/stick.py: library against stick (FR-89, D-30)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pdb_builder import Table, build, entry_row, track_row, tree_row

from trackchat.core import usb_compare as uc
from trackchat.core.keys import parse_key
from trackchat.core.track import IndexedTrack
from trackchat.device import pdb, stick
from trackchat.device.pdb import PdbExport, PdbPlaylist, PdbTrack
from trackchat.errors import ErrorCode, PluginError
from trackchat.tools import usb as usb_tool


def lib(id: str, **kw: object) -> IndexedTrack:
    base: dict[str, object] = {
        "artist": "Artist",
        "title": f"Title {id}",
        "genre": "Techno",
        "bpm": 124.0,
        "key": parse_key("8A"),
        "key_name": "8A",
        "length_s": 300,
        "path": f"/Users/me/Music/{id}.mp3",
    }
    base.update(kw)
    return IndexedTrack(id=id, **base)  # type: ignore[arg-type]


def on_stick(id: int, name: str, **kw: object) -> PdbTrack:
    base: dict[str, object] = {
        "id": id,
        "title": f"Title {name}",
        "artist": "Artist",
        "album": "",
        "genre": "Techno",
        "label": "",
        "key": "8A",
        "comment": "",
        "file_path": f"/Contents/Artist/{name}.mp3",
        "bpm": 124.0,
        "length_s": 300,
        "rating": 0,
        "color_id": 0,
        "bitrate": 320,
        "sample_rate": 44100,
        "file_size": 1,
        "date_added": "",
        "analyze_path": "",
    }
    base.update(kw)
    return PdbTrack(**base)  # type: ignore[arg-type]


def export(
    tracks: list[PdbTrack], lists: dict[str, list[int]], folder: str | None = "USB"
) -> PdbExport:
    e = PdbExport(tracks={t.id: t for t in tracks})
    parent = 0
    if folder:
        e.playlists[1] = PdbPlaylist(1, 0, folder, True, 0)
        parent = 1
    for n, (name, ids) in enumerate(lists.items(), start=10):
        e.playlists[n] = PdbPlaylist(n, parent, name, False, n, tuple(ids))
    return e


def compare(
    playlists: list[uc.LibraryPlaylist],
    e: PdbExport,
    root: str | None = "USB",
    missing: frozenset[str] = frozenset(),
) -> uc.Comparison:
    return uc.compare(playlists, e, root=root, file_on_stick=lambda p: p not in missing)


def test_in_sync_when_everything_matches() -> None:
    a, b = lib("1"), lib("2")
    e = export([on_stick(7, "1"), on_stick(8, "2")], {"Friday": [7, 8]})
    r = compare([uc.LibraryPlaylist("USB/Friday", "playlist", [a, b])], e)
    assert r.in_sync and r.tracks == [] and r.only_on_stick == []
    (p,) = r.playlists
    assert (p.status, p.stick_path) == ("same", "USB/Friday")


def test_tracks_match_by_file_name_case_and_unicode_insensitively() -> None:
    a = lib("1", path="/m/Caf\u00e9 TRACK.mp3")
    st = on_stick(7, "x", file_path="/Contents/A/cafe\u0301 track.mp3", title="Other title")
    assert uc.match_tracks([a], {7: st}) == {"1": 7}


def test_tracks_fall_back_to_artist_and_title_within_a_second() -> None:
    a = lib("1", path="/m/renamed.mp3", length_s=301)
    assert uc.match_tracks([a], {7: on_stick(7, "1")}) == {"1": 7}
    far = lib("2", path="/m/renamed.mp3", title="Title 1", length_s=310)
    assert uc.match_tracks([far], {7: on_stick(7, "1")}) == {}


def test_playlist_differences() -> None:
    a, b, c = lib("1"), lib("2"), lib("3")
    e = export(
        [on_stick(7, "1"), on_stick(8, "2"), on_stick(9, "9")],
        {"Friday": [8, 7], "Old": [9], "Extra": [7, 9]},
    )
    r = compare(
        [
            uc.LibraryPlaylist("USB/Friday", "playlist", [a, b]),  # reordered
            uc.LibraryPlaylist("USB/Extra", "playlist", [a, c]),  # c not on stick, 9 removed
            uc.LibraryPlaylist("USB/New", "smart", [a]),
        ],
        e,
    )
    by = {p.path: p for p in r.playlists}
    assert by["USB/Friday"].status == "different" and by["USB/Friday"].order_differs
    assert (by["USB/Extra"].to_add, by["USB/Extra"].to_remove) == (1, 1)
    assert by["USB/New"].status == "missing_on_stick" and by["USB/New"].stick_path is None
    assert r.only_on_stick == ["USB/Old"]
    assert [(d.problem, d.track.id if d.track else None) for d in r.tracks] == [
        ("not_on_stick", "3")
    ]
    assert r.totals["different"] == 2 and r.totals["missing_on_stick"] == 1
    assert not r.in_sync


def test_smart_playlists_ignore_order() -> None:
    a, b = lib("1"), lib("2")
    e = export([on_stick(7, "1"), on_stick(8, "2")], {"Smart": [8, 7]})
    r = compare([uc.LibraryPlaylist("USB/Smart", "smart", [a, b])], e)
    assert r.playlists[0].status == "same"


def test_playlists_match_inside_the_folder_or_by_unique_name() -> None:
    a = lib("1")
    flat = export([on_stick(7, "1")], {"Friday": [7]}, folder=None)
    r = compare([uc.LibraryPlaylist("USB/Friday", "playlist", [a])], flat)
    assert r.playlists[0].stick_path == "Friday"
    other = export([on_stick(7, "1")], {"Friday": [7]}, folder="Gigs")
    r = compare([uc.LibraryPlaylist("Sets/Friday", "playlist", [a])], other, root=None)
    assert r.playlists[0].stick_path == "Gigs/Friday"


def test_stale_fields_and_missing_files() -> None:
    a = lib("1", genre="House", bpm=125.0, rating=4, comment="new")
    st = on_stick(7, "1", genre="Techno", bpm=124.0, key="9A", comment="old")
    e = export([st], {"Friday": [7]})
    r = compare([uc.LibraryPlaylist("USB/Friday", "playlist", [a])], e, missing={st.file_path})
    assert [d.problem for d in r.tracks] == ["file_missing", "stale"]
    fields = {f.field: (f.library, f.stick) for f in r.tracks[1].fields}
    assert fields == {
        "genre": ("House", "Techno"),
        "comment": ("new", "old"),
        "bpm": ("125", "124"),
        "key": ("8A", "9A"),
        "rating": ("4", "0"),
    }
    assert r.tracks[1].playlists == ("USB/Friday",)


def test_same_values_in_other_spellings_are_not_stale() -> None:
    a = lib("1", key=parse_key("Am"), key_name="Am", title="TITLE 1 ", bpm=124.02)
    assert uc.field_diffs(a, on_stick(7, "1")) == ()
    nokey = lib("2", key=None, key_name="weird")
    assert [f.field for f in uc.field_diffs(nokey, on_stick(8, "2", key="WEIRD"))] == []


def code(name: str | None) -> ErrorCode:
    with pytest.raises(PluginError) as e:
        usb_tool.find_stick(name)
    return e.value.code


def test_finding_the_stick(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    one, two, plain = tmp_path / "ONE", tmp_path / "TWO", tmp_path / "plain"
    for v in (one, two):
        (v / "PIONEER" / "rekordbox").mkdir(parents=True)
        (v / stick.EXPORT).write_bytes(b"")
    plain.mkdir()
    (two / stick.ONELIBRARY).write_bytes(b"")
    assert stick.find_sticks(lambda: [one, two, plain]) == [one, two]
    assert stick.has_onelibrary(two) and not stick.has_onelibrary(one)

    monkeypatch.setattr(stick, "find_sticks", lambda: [one, two])
    assert usb_tool.find_stick("two") == two
    assert usb_tool.find_stick(str(one)) == one
    assert code(None) == ErrorCode.INVALID_INPUT
    assert code(str(plain)) == ErrorCode.NOT_FOUND
    monkeypatch.setattr(stick, "find_sticks", lambda: [one])
    assert usb_tool.find_stick(None) == one
    monkeypatch.setattr(stick, "find_sticks", lambda: [])
    assert code(None) == ErrorCode.NOT_FOUND


def test_mount_points_per_platform(tmp_path: Path) -> None:
    assert stick.mount_points("win32")[0] == Path("D:/")
    assert stick.mount_points("linux", {"USER": "nobody-here"}) == []
    assert isinstance(stick.mount_points("darwin"), list)


def test_a_real_file_round_trip(tmp_path: Path) -> None:
    data = build(
        [
            Table(pdb.Table.TRACKS, [track_row(7, "Title 1", "/Contents/Artist/1.mp3")]),
            Table(pdb.Table.PLAYLIST_TREE, [tree_row(10, 0, "Friday")]),
            Table(pdb.Table.PLAYLIST_ENTRIES, [entry_row(1, 7, 10)]),
        ]
    )
    e = pdb.parse(data)
    r = uc.compare(
        [
            uc.LibraryPlaylist(
                "Friday", "playlist", [lib("1", artist="", genre="", key=None, key_name=None)]
            )
        ],
        e,
        root=None,
        file_on_stick=lambda p: True,
    )
    assert r.in_sync
