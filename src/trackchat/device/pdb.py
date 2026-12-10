"""Read-only reader for a Pioneer stick's `export.pdb` (DeviceSQL) (spec §6.5, D-30).

The format is undocumented by AlphaTheta; this follows the community
reverse-engineering (Deep Symmetry's crate-digger `rekordbox_pdb.ksy`;
survey, "USB sticks and Rekordbox sync"). Only what the comparison needs is
decoded: tracks and their lookup tables, playlists and their entries. Pure:
it takes bytes and never writes. Little-endian throughout.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

HEADER_TABLES_AT = 0x1C
TABLE_POINTER = struct.Struct("<4I")  # type, empty_candidate, first_page, last_page
PAGE_HEAP = 0x28
ROW_GROUP = 16
ROW_GROUP_BYTES = 0x24  # 16 offsets, present flags, transaction flags
#: page_flags bit set on index (non-data) pages.
INDEX_PAGE = 0x40
#: Guard against a corrupt next_page loop.
MAX_PAGES = 1_000_000


class PdbError(ValueError):
    """The file isn't a DeviceSQL export or is damaged."""


class Table:
    TRACKS = 0
    GENRES = 1
    ARTISTS = 2
    ALBUMS = 3
    LABELS = 4
    KEYS = 5
    COLORS = 6
    PLAYLIST_TREE = 7
    PLAYLIST_ENTRIES = 8


#: Indexes into a track row's 21 string offsets.
TRACK_STRINGS = {
    "isrc": 0,
    "date_added": 10,
    "release_date": 11,
    "mix_name": 12,
    "analyze_path": 14,
    "comment": 16,
    "title": 17,
    "filename": 19,
    "file_path": 20,
}


@dataclass(frozen=True)
class PdbTrack:
    id: int
    title: str
    artist: str
    album: str
    genre: str
    label: str
    key: str
    comment: str
    file_path: str  # from the stick's root, like /Contents/Artist/Album/Track.mp3
    bpm: float | None
    length_s: int
    rating: int  # 0 to 5
    color_id: int
    bitrate: int
    sample_rate: int
    file_size: int
    date_added: str
    analyze_path: str


@dataclass(frozen=True)
class PdbPlaylist:
    id: int
    parent_id: int  # 0 at the top level
    name: str
    is_folder: bool
    sort_order: int
    track_ids: tuple[int, ...] = ()  # in entry order


@dataclass
class PdbExport:
    tracks: dict[int, PdbTrack] = field(default_factory=dict)
    playlists: dict[int, PdbPlaylist] = field(default_factory=dict)

    def playlist_paths(self) -> dict[int, str]:
        """Playlist ID -> path like "Gigs/Friday", in the same form as the library's."""
        out: dict[int, str] = {}

        def path(pid: int, depth: int = 0) -> str:
            if pid in out:
                return out[pid]
            p = self.playlists[pid]
            parent = self.playlists.get(p.parent_id)
            if parent is None or depth > 64:
                out[pid] = p.name
            else:
                out[pid] = f"{path(parent.id, depth + 1)}/{p.name}"
            return out[pid]

        for pid in self.playlists:
            path(pid)
        return out


def _u8(b: bytes, at: int) -> int:
    return b[at]


def _u16(b: bytes, at: int) -> int:
    return int(struct.unpack_from("<H", b, at)[0])


def _u32(b: bytes, at: int) -> int:
    return int(struct.unpack_from("<I", b, at)[0])


def read_string(b: bytes, at: int) -> str:
    """A DeviceSQL string: short ASCII, long ASCII or long UTF-16LE."""
    kind = b[at]
    if kind & 1:
        n = (kind >> 1) - 1
        return b[at + 1 : at + 1 + n].decode("ascii", "replace")
    length = _u16(b, at + 1)
    body = b[at + 4 : at + length]
    if kind == 0x40:
        return body.decode("ascii", "replace")
    if kind == 0x90:
        return body.decode("utf-16-le", "replace")
    raise PdbError(f"unknown string kind 0x{kind:02x} at 0x{at:x}")


class Reader:
    def __init__(self, data: bytes) -> None:
        if len(data) < 0x40 or _u32(data, 0) != 0:
            raise PdbError("not a DeviceSQL file")
        self.data = data
        self.page_size = _u32(data, 4)
        if self.page_size < 512 or self.page_size > 65536 or len(data) % self.page_size:
            raise PdbError(f"odd page size {self.page_size}")
        n_tables = _u32(data, 8)
        self.tables: dict[int, tuple[int, int]] = {}
        for i in range(n_tables):
            t, _empty, first, last = TABLE_POINTER.unpack_from(
                data, HEADER_TABLES_AT + i * TABLE_POINTER.size
            )
            self.tables[t] = (first, last)

    def rows(self, table: int) -> Iterator[int]:
        """Absolute offsets of every live row in a table, in page order."""
        if table not in self.tables:
            return
        first, last = self.tables[table]
        page, seen = first, 0
        n_pages = len(self.data) // self.page_size
        while True:
            if page >= n_pages or seen > MAX_PAGES:
                raise PdbError(f"table {table}: page {page} out of range")
            base = page * self.page_size
            flags = _u8(self.data, base + 0x1B)
            if _u32(self.data, base + 8) == table and not flags & INDEX_PAGE:
                yield from self._page_rows(base)
            if page == last:
                return
            page = _u32(self.data, base + 0x0C)
            seen += 1

    def _page_rows(self, base: int) -> Iterator[int]:
        packed = _u32(self.data, base + 0x18)
        n_offsets = packed & 0x1FFF  # the low 13 bits: row slots, used or not
        end = base + self.page_size
        for g in range((n_offsets + ROW_GROUP - 1) // ROW_GROUP):
            gend = end - g * ROW_GROUP_BYTES
            present = _u16(self.data, gend - 4)
            for k in range(min(ROW_GROUP, n_offsets - g * ROW_GROUP)):
                if present >> k & 1:
                    yield base + PAGE_HEAP + _u16(self.data, gend - 6 - 2 * k)


def _names(r: Reader, table: int, id_at: int, name_at: int) -> dict[int, str]:
    d = r.data
    return {_u32(d, row + id_at): read_string(d, row + name_at) for row in r.rows(table)}


def _artists(r: Reader) -> dict[int, str]:
    d, out = r.data, {}
    for row in r.rows(Table.ARTISTS):
        far = _u16(d, row) == 0x64
        ofs = _u16(d, row + 0x0A) if far else _u8(d, row + 0x09)
        out[_u32(d, row + 4)] = read_string(d, row + ofs)
    return out


def _albums(r: Reader) -> dict[int, str]:
    d, out = r.data, {}
    for row in r.rows(Table.ALBUMS):
        far = _u16(d, row) == 0x84
        ofs = _u16(d, row + 0x16) if far else _u8(d, row + 0x15)
        out[_u32(d, row + 0x0C)] = read_string(d, row + ofs)
    return out


def parse(data: bytes) -> PdbExport:
    r = Reader(data)
    d = r.data
    genres = _names(r, Table.GENRES, 0, 4)
    labels = _names(r, Table.LABELS, 0, 4)
    keys = _names(r, Table.KEYS, 0, 8)
    artists = _artists(r)
    albums = _albums(r)

    out = PdbExport()
    for row in r.rows(Table.TRACKS):

        def s(name: str, row: int = row) -> str:
            return read_string(d, row + _u16(d, row + 0x5E + 2 * TRACK_STRINGS[name]))

        tempo = _u32(d, row + 0x38)
        tid = _u32(d, row + 0x48)
        out.tracks[tid] = PdbTrack(
            id=tid,
            title=s("title"),
            artist=artists.get(_u32(d, row + 0x44), ""),
            album=albums.get(_u32(d, row + 0x40), ""),
            genre=genres.get(_u32(d, row + 0x3C), ""),
            label=labels.get(_u32(d, row + 0x28), ""),
            key=keys.get(_u32(d, row + 0x20), ""),
            comment=s("comment"),
            file_path=s("file_path"),
            bpm=tempo / 100 if tempo else None,
            length_s=_u16(d, row + 0x54),
            rating=_u8(d, row + 0x59),
            color_id=_u8(d, row + 0x58),
            bitrate=_u32(d, row + 0x30),
            sample_rate=_u32(d, row + 0x08),
            file_size=_u32(d, row + 0x10),
            date_added=s("date_added"),
            analyze_path=s("analyze_path"),
        )

    entries: dict[int, list[tuple[int, int]]] = {}
    for row in r.rows(Table.PLAYLIST_ENTRIES):
        idx, track, pl = _u32(d, row), _u32(d, row + 4), _u32(d, row + 8)
        entries.setdefault(pl, []).append((idx, track))
    for row in r.rows(Table.PLAYLIST_TREE):
        pid = _u32(d, row + 0x0C)
        out.playlists[pid] = PdbPlaylist(
            id=pid,
            parent_id=_u32(d, row),
            name=read_string(d, row + 0x14),
            is_folder=_u32(d, row + 0x10) != 0,
            sort_order=_u32(d, row + 0x08),
            track_ids=tuple(t for _, t in sorted(entries.get(pid, []))),
        )
    return out


def read_export(path: Path) -> PdbExport:
    """Parse an export.pdb file. Opens it read-only; never writes."""
    with path.open("rb") as f:
        return parse(f.read())
