"""The read handle and library facts (spec §6.1, FR-01, FR-02).

All methods are synchronous and must run on the runtime's single library
thread: a SQLAlchemy session and pyrekordbox's change tracker are not
thread-safe. The read handle never assigns to ORM attributes (D-17).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pyrekordbox import Rekordbox6Database
from pyrekordbox.config import get_config
from sqlalchemy import text

from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library import fingerprint as fp
from claude_rekordbox.library.index import LibraryIndex, build_index
from claude_rekordbox.library.schema_check import check_schema

log = logging.getLogger(__name__)

SPECIAL_PLAYLIST_IDS = ("100000", "200000")
#: Live, local tracks: tombstones and streaming tracks are never shown (spec §6.3).
LIVE_TRACK_SQL = "COALESCE(rb_local_deleted, 0) = 0 AND COALESCE(ServiceID, 0) = 0"


@dataclass(frozen=True)
class LibraryInfo:
    db_path: Path
    db_version: str | None
    track_count: int
    playlist_count: int
    schema_issues: tuple[str, ...]
    local_usn: int


def resolve_db_path(override: Path | None) -> tuple[Path | None, list[str]]:
    """Return the master.db to open (or None) and every place that was tried."""
    if override is not None:
        path = override.expanduser()
        return (path if path.is_file() else None), [str(path)]
    tried: list[str] = []
    for section in ("rekordbox7", "rekordbox6"):
        conf: dict[str, Any] = get_config(section) or {}
        db_path = conf.get("db_path")
        if db_path:
            tried.append(str(db_path))
            if Path(db_path).is_file():
                return Path(db_path), tried
        else:
            tried.append(f"{section}: no install found")
    return None, tried


class Library:
    """Owns the read handle for one master.db; reopens it when the library changes."""

    def __init__(self, db_path: Path | None = None, *, unlock: bool = True) -> None:
        self._override = db_path
        self._unlock = unlock
        self._db: Rekordbox6Database | None = None
        self._path: Path | None = None
        self._fingerprint: fp.Fingerprint | None = None
        self._schema_issues: tuple[str, ...] = ()
        self._index: LibraryIndex | None = None

    @property
    def override(self) -> Path | None:
        return self._override

    @property
    def unlock(self) -> bool:
        return self._unlock

    @property
    def path(self) -> Path:
        """The open master.db (opens the library if needed)."""
        self.db()
        assert self._path is not None
        return self._path

    def fingerprint(self) -> fp.Fingerprint:
        """The current fingerprint, reopening the handle first if the library changed."""
        self.db()
        assert self._fingerprint is not None
        return self._fingerprint

    def _open(self) -> None:
        path, tried = resolve_db_path(self._override)
        if path is None:
            raise PluginError(
                ErrorCode.LIBRARY_NOT_FOUND,
                "no Rekordbox library found. Tried: " + "; ".join(tried),
            )
        try:
            db = Rekordbox6Database(path=path, unlock=self._unlock)
        except Exception as exc:
            raise PluginError(
                ErrorCode.LIBRARY_NOT_FOUND,
                f"cannot open {path}: {type(exc).__name__}: {exc}",
            ) from exc
        self._db, self._path = db, path
        self._schema_issues = tuple(check_schema(db.engine))
        self._fingerprint = self._current_fingerprint()
        log.info("library opened (schema issues: %d)", len(self._schema_issues))

    def _current_fingerprint(self) -> fp.Fingerprint:
        assert self._db is not None and self._path is not None
        usn = self._scalar("SELECT int_1 FROM agentRegistry WHERE registry_id = 'localUpdateCount'")
        return fp.compute(self._path.parent, int(usn or 0))

    def _scalar(self, sql: str) -> Any:
        # Core SQL, not the ORM: the identity map would return stale rows (survey).
        assert self._db is not None
        return self._db.session.execute(text(sql)).scalar()

    def db(self) -> Rekordbox6Database:
        """The read handle, reopened first if the library changed since last use."""
        if self._db is None:
            self._open()
        elif self._schema_ok() and self._current_fingerprint() != self._fingerprint:
            log.info("library changed; reopening the read handle")
            self.close()
            self._open()
        assert self._db is not None
        return self._db

    def _schema_ok(self) -> bool:
        return not any(i.startswith("missing table agentRegistry") for i in self._schema_issues)

    def info(self) -> LibraryInfo:
        self.db()
        assert self._path is not None and self._fingerprint is not None
        issues = self._schema_issues
        tracks = playlists = 0
        version: str | None = None
        if not issues:
            tracks = int(self._scalar(f"SELECT COUNT(*) FROM djmdContent WHERE {LIVE_TRACK_SQL}"))
            playlists = int(
                self._scalar(
                    "SELECT COUNT(*) FROM djmdPlaylist WHERE Attribute IN (0, 4) "
                    f"AND ID NOT IN {SPECIAL_PLAYLIST_IDS} "
                    "AND COALESCE(rb_local_deleted, 0) = 0"
                )
            )
            version = self._scalar("SELECT DBVersion FROM djmdProperty")
        return LibraryInfo(
            db_path=self._path,
            db_version=str(version) if version is not None else None,
            track_count=tracks,
            playlist_count=playlists,
            schema_issues=issues,
            local_usn=self._fingerprint.local_usn,
        )

    def index(self) -> LibraryIndex:
        """The track index, rebuilt whenever the read handle is reopened (spec §6.3)."""
        db = self.db()
        if self._schema_issues:
            raise PluginError(
                ErrorCode.UNSUPPORTED_SCHEMA,
                "unknown Rekordbox schema: " + "; ".join(self._schema_issues[:10]),
            )
        if self._index is None:
            self._index = build_index(db.session)
        return self._index

    def close(self) -> None:
        if self._db is not None:
            try:
                self._db.close()
            finally:
                self._db.engine.dispose()
        self._db = None
        self._fingerprint = None
        self._index = None
