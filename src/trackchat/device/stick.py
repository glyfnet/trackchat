"""Find a mounted Pioneer USB stick (spec §6.5, D-30). Reads only.

A stick is any mounted volume with `PIONEER/rekordbox/export.pdb`. Nothing
here opens a database on the stick: `export.pdb` is read as bytes, and the
SQLite files (OneLibrary, sync) are only checked for existence, since
opening them would write their -wal and -shm files.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path

EXPORT = Path("PIONEER") / "rekordbox" / "export.pdb"
ONELIBRARY = Path("PIONEER") / "rekordbox" / "exportLibrary.db"


def mount_points(platform: str = sys.platform, env: dict[str, str] | None = None) -> list[Path]:
    """Where removable volumes are mounted on this platform."""
    env = dict(os.environ) if env is None else env
    if platform == "darwin":
        return _children(Path("/Volumes"))
    if platform == "win32":
        return [Path(f"{letter}:/") for letter in "DEFGHIJKLMNOPQRSTUVWXYZ"]
    user = env.get("USER", "")
    return _children(Path("/media") / user) + _children(Path("/run/media") / user)


def _children(folder: Path) -> list[Path]:
    try:
        return sorted(p for p in folder.iterdir() if p.is_dir())
    except OSError:
        return []


def is_stick(root: Path) -> bool:
    try:
        return (root / EXPORT).is_file()
    except OSError:
        return False


def find_sticks(mounts: Callable[[], list[Path]] = mount_points) -> list[Path]:
    return [m for m in mounts() if is_stick(m)]


def has_onelibrary(root: Path) -> bool:
    try:
        return (root / ONELIBRARY).is_file()
    except OSError:
        return False
