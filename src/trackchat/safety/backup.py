"""Plugin backups: create, list, prune, restore (spec §10.2 step 7, §10.3, D-10, D-19).

A backup folder holds master.db with its -wal/-shm (when they exist),
masterPlaylists6.xml, optional share/ files, and backup.json with the
reason, plan summary, DB version, local USN and a SHA-256 per file.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trackchat.errors import ErrorCode, PluginError
from trackchat.models.plan import BackupInfo
from trackchat.progress import human_size, step

LIBRARY_FILES = ("master.db", "master.db-wal", "master.db-shm", "masterPlaylists6.xml")
WAL_FILES = ("master.db-wal", "master.db-shm")
_ID_RE = re.compile(r"^\d{8}T\d{12}Z-[a-z_-]+$")


def backups_dir(data_dir: Path) -> Path:
    return data_dir / "backups"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _folder(data_dir: Path, backup_id: str) -> Path:
    if not _ID_RE.match(backup_id):
        raise PluginError(ErrorCode.NOT_FOUND, f"no backup {backup_id!r}")
    path = backups_dir(data_dir) / backup_id
    if not (path / "backup.json").is_file():
        raise PluginError(ErrorCode.NOT_FOUND, f"no backup {backup_id!r}")
    return path


def load_meta(data_dir: Path, backup_id: str) -> dict[str, Any]:
    meta: dict[str, Any] = json.loads((_folder(data_dir, backup_id) / "backup.json").read_text())
    return meta


def create_backup(
    data_dir: Path,
    db_dir: Path,
    *,
    reason: str,
    summary: str,
    db_version: str | None,
    local_usn: int,
    share_files: list[str] | None = None,
) -> str:
    """Copy the library files (and share files) into a new backup folder; return its ID."""
    root = backups_dir(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    sources = [db_dir / n for n in LIBRARY_FILES if (db_dir / n).is_file()]
    shares = [Path(p) for p in share_files or [] if Path(p).is_file()]
    size = sum(p.stat().st_size for p in [*sources, *shares])
    free = shutil.disk_usage(root).free
    if free < 2 * size:
        raise PluginError(
            ErrorCode.WRITE_FAILED,
            f"not enough disk space for a backup ({size} bytes needed twice, {free} free); "
            "nothing was written",
        )

    what = f"{len(sources)} database files" + (
        f" and {len(shares)} analysis files" if shares else ""
    )
    step(f"Backing up the library first ({what}, {human_size(size)})")
    created = datetime.now(UTC)
    backup_id = f"{created.strftime('%Y%m%dT%H%M%S%f')}Z-{reason}"
    partial = root / f"{backup_id}.partial"
    partial.mkdir()
    try:
        hashes: dict[str, str] = {}
        for src in sources:
            shutil.copy2(src, partial / src.name)
            hashes[src.name] = _sha256(partial / src.name)
        share_rel: list[str] = []
        for src in shares:
            rel = src.resolve().relative_to(db_dir.resolve())
            dst = partial / "share_files" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            share_rel.append(rel.as_posix())
        meta = {
            "backup_id": backup_id,
            "created_at": created.isoformat(),
            "reason": reason,
            "summary": summary,
            "db_version": db_version,
            "local_usn": local_usn,
            "files": hashes,
            "had_wal": [n for n in WAL_FILES if n in hashes],
            "share_files": share_rel,
            "size": size,
        }
        (partial / "backup.json").write_text(json.dumps(meta, indent=2))
        partial.rename(root / backup_id)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    step(f"Backup saved and checked: {backup_id}")
    return backup_id


def discard_backup(data_dir: Path, backup_id: str) -> None:
    shutil.rmtree(_folder(data_dir, backup_id), ignore_errors=True)


def list_backups(data_dir: Path) -> list[BackupInfo]:
    out: list[BackupInfo] = []
    root = backups_dir(data_dir)
    if not root.is_dir():
        return out
    for meta_path in root.glob("*/backup.json"):
        try:
            meta = json.loads(meta_path.read_text())
            out.append(
                BackupInfo(
                    backup_id=meta["backup_id"],
                    created_at=datetime.fromisoformat(meta["created_at"]),
                    reason=meta["reason"],
                    summary=meta.get("summary", ""),
                    size=int(meta.get("size", 0)),
                    files=sorted(meta["files"]) + meta.get("share_files", []),
                )
            )
        except (OSError, ValueError, KeyError, TypeError):
            continue
    out.sort(key=lambda b: b.created_at, reverse=True)
    return out


def latest_backup_time(data_dir: Path) -> datetime | None:
    """The newest backup's creation time, if any (FR-02)."""
    backups = list_backups(data_dir)
    return backups[0].created_at if backups else None


def prune(data_dir: Path, keep: int) -> list[str]:
    """Delete the oldest backups beyond `keep` (FR-53). Returns the removed IDs."""
    removed = []
    for info in list_backups(data_dir)[keep:]:
        shutil.rmtree(backups_dir(data_dir) / info.backup_id, ignore_errors=True)
        removed.append(info.backup_id)
    if removed:
        step(f"Removed {len(removed)} old backup(s), keeping the newest {keep}")
    return removed


def restore_files(data_dir: Path, backup_id: str, db_dir: Path) -> None:
    """Put a backup's files back (spec §10.3 steps 2-4). Callers hold the locks and
    have closed every handle on the library."""
    folder = _folder(data_dir, backup_id)
    meta = load_meta(data_dir, backup_id)
    files: dict[str, str] = meta["files"]
    staged: list[tuple[Path, Path]] = []
    try:
        for name, digest in files.items():
            tmp = db_dir / f"{name}.restore-tmp"
            shutil.copy2(folder / name, tmp)
            if _sha256(tmp) != digest:
                raise PluginError(ErrorCode.WRITE_FAILED, f"backup file {name} is corrupt")
            staged.append((tmp, db_dir / name))
    except BaseException:
        for name in files:
            (db_dir / f"{name}.restore-tmp").unlink(missing_ok=True)
        raise
    for tmp, live in staged:
        os.replace(tmp, live)
    # A stale WAL next to the restored master.db would be replayed onto it.
    for name in WAL_FILES:
        if name not in files:
            (db_dir / name).unlink(missing_ok=True)
    for rel in meta.get("share_files", []):
        dst = db_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(folder / "share_files" / rel, dst)
