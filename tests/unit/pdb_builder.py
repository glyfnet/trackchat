"""Build small synthetic export.pdb files for tests (spec §12.2, T33).

Writes the layout `trackchat.device.pdb` reads: a header page, then each
table as a chain of data pages with row groups of 16 at the page end. It can
split a table over several pages, insert an index page, and mark rows as
deleted, so the reader's page and row walking is tested on CI without a stick.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

PAGE = 4096
HEAP = 0x28


def string(text: str) -> bytes:
    if text.isascii() and len(text) <= 126:
        return bytes([((len(text) + 1) << 1) | 1]) + text.encode("ascii")
    if text.isascii():
        body = text.encode("ascii")
        return bytes([0x40]) + struct.pack("<H", len(body) + 4) + b"\0" + body
    body = text.encode("utf-16-le")
    return bytes([0x90]) + struct.pack("<H", len(body) + 4) + b"\0" + body


def track_row(
    id: int,
    title: str,
    file_path: str,
    *,
    artist_id: int = 0,
    album_id: int = 0,
    genre_id: int = 0,
    label_id: int = 0,
    key_id: int = 0,
    comment: str = "",
    bpm: float | None = 124.0,
    length_s: int = 300,
    rating: int = 0,
    bitrate: int = 320,
    file_size: int = 1000,
) -> bytes:
    head = bytearray(0x5E + 21 * 2)
    struct.pack_into("<HH", head, 0, 0x24, 0)
    struct.pack_into("<I", head, 0x08, 44100)
    struct.pack_into("<I", head, 0x10, file_size)
    struct.pack_into("<I", head, 0x20, key_id)
    struct.pack_into("<I", head, 0x28, label_id)
    struct.pack_into("<I", head, 0x30, bitrate)
    struct.pack_into("<I", head, 0x38, round((bpm or 0) * 100))
    struct.pack_into("<I", head, 0x3C, genre_id)
    struct.pack_into("<I", head, 0x40, album_id)
    struct.pack_into("<I", head, 0x44, artist_id)
    struct.pack_into("<I", head, 0x48, id)
    struct.pack_into("<H", head, 0x54, length_s)
    head[0x59] = rating
    values = {16: comment, 17: title, 19: file_path.rsplit("/", 1)[-1], 20: file_path}
    values[10] = "2026-12-01"
    values[14] = f"/PIONEER/USBANLZ/P000/{id:08X}/ANLZ0000.DAT"
    body = bytearray()
    for i in range(21):
        struct.pack_into("<H", head, 0x5E + 2 * i, len(head) + len(body))
        body += string(values.get(i, ""))
    return bytes(head + body)


def artist_row(id: int, name: str, far: bool = False) -> bytes:
    if far:
        return struct.pack("<HHIBBH", 0x64, 0, id, 3, 0, 12) + string(name)
    return struct.pack("<HHIBB", 0x60, 0, id, 3, 10) + string(name)


def album_row(id: int, name: str, far: bool = False) -> bytes:
    if far:
        return struct.pack("<HHIIIIBBH", 0x84, 0, 0, 0, id, 0, 3, 0, 24) + string(name)
    return struct.pack("<HHIIIIBB", 0x80, 0, 0, 0, id, 0, 3, 22) + string(name)


def id_name_row(id: int, name: str) -> bytes:  # genres, labels
    return struct.pack("<I", id) + string(name)


def key_row(id: int, name: str) -> bytes:
    return struct.pack("<II", id, id) + string(name)


def tree_row(id: int, parent: int, name: str, folder: bool = False, order: int = 0) -> bytes:
    return struct.pack("<IIIII", parent, 0, order, id, 1 if folder else 0) + string(name)


def entry_row(index: int, track_id: int, playlist_id: int) -> bytes:
    return struct.pack("<III", index, track_id, playlist_id)


@dataclass
class Table:
    type: int
    rows: list[bytes] = field(default_factory=list)
    deleted: set[int] = field(default_factory=set)  # row numbers to mark absent
    rows_per_page: int = 40
    index_page_first: bool = False


def _page(index: int, type: int, next_page: int, rows: list[bytes], absent: set[int]) -> bytes:
    page = bytearray(PAGE)
    struct.pack_into("<IIII", page, 0, 0, index, type, next_page)
    heap = bytearray()
    offsets = []
    for r in rows:
        offsets.append(len(heap))
        heap += r
        heap += b"\0" * (-len(heap) % 4)
    groups = (len(rows) + 15) // 16
    assert HEAP + len(heap) + groups * 0x24 <= PAGE, "rows don't fit; lower rows_per_page"
    page[HEAP : HEAP + len(heap)] = heap
    struct.pack_into("<I", page, 0x18, len(rows) | (len(rows) << 13))
    page[0x1B] = 0x24  # data page
    for g in range(groups):
        end = PAGE - g * 0x24
        flags = 0
        for k in range(min(16, len(rows) - g * 16)):
            n = g * 16 + k
            struct.pack_into("<H", page, end - 6 - 2 * k, offsets[n])
            if n not in absent:
                flags |= 1 << k
        struct.pack_into("<H", page, end - 4, flags)
    return bytes(page)


def build(tables: list[Table]) -> bytes:
    pages: list[bytes] = [b""]  # page 0 is the header, filled in last
    pointers = []
    for t in tables:
        chunks = [t.rows[i : i + t.rows_per_page] for i in range(0, len(t.rows), t.rows_per_page)]
        chunks = chunks or [[]]
        first = len(pages)
        n_pages = len(chunks) + (1 if t.index_page_first else 0)
        indexes = list(range(first, first + n_pages))
        k = 0
        for i, pidx in enumerate(indexes):
            nxt = indexes[i + 1] if i + 1 < len(indexes) else pidx
            if t.index_page_first and i == 0:
                page = bytearray(PAGE)
                struct.pack_into("<IIII", page, 0, 0, pidx, t.type, nxt)
                page[0x1B] = 0x64  # index page
                pages.append(bytes(page))
                continue
            base = k * t.rows_per_page
            absent = {n - base for n in t.deleted if base <= n < base + len(chunks[k])}
            pages.append(_page(pidx, t.type, nxt, chunks[k], absent))
            k += 1
        pointers.append((t.type, 0, first, indexes[-1]))
    header = bytearray(PAGE)
    struct.pack_into("<IIIIIII", header, 0, 0, PAGE, len(pointers), len(pages), 0, 1, 0)
    for i, p in enumerate(pointers):
        struct.pack_into("<4I", header, 0x1C + 16 * i, *p)
    pages[0] = bytes(header)
    return b"".join(pages)
