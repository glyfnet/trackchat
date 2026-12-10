"""device/pdb.py: reading a stick's export.pdb (FR-89, D-30), on synthetic files."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest
from pdb_builder import (
    Table,
    album_row,
    artist_row,
    build,
    entry_row,
    id_name_row,
    key_row,
    string,
    track_row,
    tree_row,
)

from trackchat.device import pdb


def sample(n_tracks: int = 3, **track_table: object) -> bytes:
    tracks = [
        track_row(
            i, f"Title {i}", f"/Contents/A/B/{i}.mp3", artist_id=1, album_id=1, genre_id=1, key_id=1
        )
        for i in range(1, n_tracks + 1)
    ]
    return build(
        [
            Table(pdb.Table.TRACKS, tracks, **track_table),  # type: ignore[arg-type]
            Table(pdb.Table.GENRES, [id_name_row(1, "Techno")]),
            Table(
                pdb.Table.ARTISTS, [artist_row(1, "Artist"), artist_row(2, "Far Artist", far=True)]
            ),
            Table(pdb.Table.ALBUMS, [album_row(1, "Album"), album_row(2, "Far Album", far=True)]),
            Table(pdb.Table.LABELS, [id_name_row(1, "Label")]),
            Table(pdb.Table.KEYS, [key_row(1, "8A")]),
            Table(
                pdb.Table.PLAYLIST_TREE,
                [tree_row(10, 0, "Gigs", folder=True), tree_row(11, 10, "Friday")],
            ),
            Table(
                pdb.Table.PLAYLIST_ENTRIES,
                [entry_row(2, 1, 11), entry_row(1, 3, 11)],
            ),
        ]
    )


def test_reads_tracks_with_their_lookups() -> None:
    e = pdb.parse(sample())
    assert sorted(e.tracks) == [1, 2, 3]
    t = e.tracks[1]
    assert (t.title, t.artist, t.album, t.genre, t.key, t.label) == (
        "Title 1",
        "Artist",
        "Album",
        "Techno",
        "8A",
        "",
    )
    assert t.file_path == "/Contents/A/B/1.mp3" and t.bpm == 124.0 and t.length_s == 300
    assert t.analyze_path.startswith("/PIONEER/USBANLZ/")


def test_playlists_have_paths_and_entry_order() -> None:
    e = pdb.parse(sample())
    assert e.playlists[10].is_folder and not e.playlists[11].is_folder
    assert e.playlist_paths() == {10: "Gigs", 11: "Gigs/Friday"}
    assert e.playlists[11].track_ids == (3, 1)  # sorted by entry index


def test_rows_over_several_pages() -> None:
    e = pdb.parse(sample(n_tracks=45, rows_per_page=8))
    assert sorted(e.tracks) == list(range(1, 46))


def test_row_groups_deleted_rows_and_index_pages() -> None:
    entries = [entry_row(i, i, 11) for i in range(1, 41)]  # 40 rows: three groups
    data = build(
        [
            Table(pdb.Table.TRACKS, [], index_page_first=True),
            Table(pdb.Table.PLAYLIST_TREE, [tree_row(11, 0, "List")]),
            Table(pdb.Table.PLAYLIST_ENTRIES, entries, deleted={0, 17, 39}, index_page_first=True),
        ]
    )
    e = pdb.parse(data)
    assert e.tracks == {}
    assert e.playlists[11].track_ids == tuple(i for i in range(1, 41) if i not in (1, 18, 40))


def test_strings_of_every_kind() -> None:
    for text in ("", "short", "x" * 200, "Ünïcødé ☺"):
        assert pdb.read_string(b"\0" + string(text), 1) == text
    with pytest.raises(pdb.PdbError):
        pdb.read_string(bytes([0x42, 5, 0, 0, 0]), 0)


def test_far_artist_and_album_offsets() -> None:
    data = build(
        [
            Table(
                pdb.Table.TRACKS, [track_row(1, "T", "/Contents/t.mp3", artist_id=2, album_id=2)]
            ),
            Table(pdb.Table.ARTISTS, [artist_row(2, "Far Artist", far=True)]),
            Table(pdb.Table.ALBUMS, [album_row(2, "Far Album", far=True)]),
        ]
    )
    t = pdb.parse(data).tracks[1]
    assert (t.artist, t.album) == ("Far Artist", "Far Album")


def test_rejects_files_that_arent_exports(tmp_path: Path) -> None:
    with pytest.raises(pdb.PdbError):
        pdb.parse(b"\1" * 8192)
    with pytest.raises(pdb.PdbError):
        pdb.parse(struct.pack("<II", 0, 1000) + b"\0" * 8000)
    bad = bytearray(sample())
    struct.pack_into("<I", bad, 0x1C + 8, 999)  # tracks' first page out of range
    with pytest.raises(pdb.PdbError):
        pdb.parse(bytes(bad))
    f = tmp_path / "export.pdb"
    f.write_bytes(sample())
    assert len(pdb.read_export(f).tracks) == 3
