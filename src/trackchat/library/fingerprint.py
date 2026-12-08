"""Library fingerprint: detects changes made outside this process (spec §6.1)."""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

WATCHED = ("master.db", "master.db-wal", "masterPlaylists6.xml")


class Fingerprint(NamedTuple):
    local_usn: int
    #: (name, mtime_ns, size) for each watched file that exists.
    files: tuple[tuple[str, int, int], ...]


def file_stamps(db_dir: Path) -> tuple[tuple[str, int, int], ...]:
    out = []
    for name in WATCHED:
        try:
            st = (db_dir / name).stat()
        except FileNotFoundError:
            continue
        out.append((name, st.st_mtime_ns, st.st_size))
    return tuple(out)


def compute(db_dir: Path, local_usn: int) -> Fingerprint:
    return Fingerprint(local_usn, file_stamps(db_dir))
