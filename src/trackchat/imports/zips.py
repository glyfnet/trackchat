"""Inspect and safely extract a zip of downloaded tracks (spec §9.13, FR-90).

Only audio files are extracted, into a new folder, and nothing existing is
ever overwritten. Unsafe member paths (absolute, `..`, drive letters) and
archives that would unpack to more than the limits are refused. macOS
resource forks (`__MACOSX/`, `._*`) and `.DS_Store` are ignored.
"""

from __future__ import annotations

import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

#: What Rekordbox imports (survey, "Database values").
AUDIO = {".mp3", ".m4a", ".aac", ".mp4", ".wav", ".aif", ".aiff", ".flac"}
MAX_FILES = 2000
MAX_TOTAL_BYTES = 20 * 1000**3
#: A member this much bigger than its compressed size is treated as a zip bomb.
MAX_RATIO = 200
MIN_RATIO_CHECK_BYTES = 50 * 1000**2
JUNK = ("__MACOSX/",)


class ZipProblem(ValueError):
    """The archive can't be read or is refused."""


@dataclass(frozen=True)
class Member:
    name: str  # as stored in the zip
    rel: PurePosixPath | None  # safe relative path to extract to; None if unsafe
    size: int
    compressed: int

    @property
    def kind(self) -> str:
        if self.rel is None:
            return "unsafe_path"
        return "audio" if self.rel.suffix.lower() in AUDIO else "other"


def safe_rel(name: str) -> PurePosixPath | None:
    """The member's path inside the target folder, or None if it could escape it."""
    name = name.replace("\\", "/")
    if name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        return None
    parts = [p for p in PurePosixPath(name).parts if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return PurePosixPath(*parts)


def _junk(name: str) -> bool:
    base = name.rsplit("/", 1)[-1]
    return name.startswith(JUNK) or base.startswith("._") or base == ".DS_Store"


def members(path: Path) -> list[Member]:
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
    except (OSError, zipfile.BadZipFile) as exc:
        raise ZipProblem(f"can't read {path.name}: {exc}") from exc
    out = [
        Member(i.filename, safe_rel(i.filename), i.file_size, i.compress_size)
        for i in infos
        if not i.is_dir() and not _junk(i.filename)
    ]
    if len(out) > MAX_FILES:
        raise ZipProblem(f"{path.name} has {len(out)} files; the limit is {MAX_FILES}")
    total = sum(m.size for m in out)
    if total > MAX_TOTAL_BYTES:
        raise ZipProblem(f"{path.name} unpacks to {total / 1e9:.1f} GB; the limit is 20 GB")
    for m in out:
        if m.size > MIN_RATIO_CHECK_BYTES and m.size > MAX_RATIO * max(m.compressed, 1):
            raise ZipProblem(f"{m.name} expands {m.size // max(m.compressed, 1)}x: refused")
    return out


def target_folder(import_folder: Path, zip_path: Path) -> Path:
    """A folder named after the zip that doesn't exist yet: "Name", "Name 2", ..."""
    base = import_folder / zip_path.stem.strip()
    n, out = 1, base
    while out.exists():
        n += 1
        out = base.with_name(f"{base.name} {n}")
    return out


def extract_audio(zip_path: Path, folder: Path) -> list[Path]:
    """Extract the audio members into `folder`, which must not exist yet."""
    if folder.exists():
        raise ZipProblem(f"{folder} already exists")
    wanted = [m for m in members(zip_path) if m.kind == "audio"]
    if not wanted:
        raise ZipProblem(f"{zip_path.name} has no audio files")
    written: list[Path] = []
    folder.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as zf:
        for m in wanted:
            assert m.rel is not None
            dest = folder.joinpath(*m.rel.parts)
            if dest.exists():  # two members that differ only in case on this file system
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            part = dest.with_name(dest.name + ".part")
            with zf.open(m.name) as src, part.open("xb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
            part.rename(dest)
            written.append(dest)
    return written
