"""`list_history` and `get_history_tracks` (spec §8.1, FR-81): read-only."""

from __future__ import annotations

from datetime import date

from trackchat.errors import ErrorCode, PluginError
from trackchat.library import reads
from trackchat.library.index import LibraryIndex
from trackchat.library.reads import HistoryRow
from trackchat.models.history import HistoryList, HistorySession, HistoryTracks
from trackchat.runtime import Runtime
from trackchat.tools.search import summary

MAX_SESSIONS = 200


def _sessions(rows: list[HistoryRow]) -> list[HistoryRow]:
    """Sessions only, newest first."""
    out = [r for r in rows if not r.is_folder]
    return sorted(out, key=lambda r: (r.created or date.min, r.seq, r.id), reverse=True)


def _view(row: HistoryRow, songs: list[str], idx: LibraryIndex) -> HistorySession:
    return HistorySession(
        id=row.id,
        name=row.name,
        date=row.created,
        track_count=sum(1 for c in songs if c in idx.by_id),
    )


def list_history(
    rt: Runtime,
    since: date | None = None,
    until: date | None = None,
    offset: int = 0,
    limit: int = 50,
) -> HistoryList:
    lib = rt.library(rt.load_config())
    idx = lib.index()
    if offset < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "offset must be 0 or more")
    rows = [
        r
        for r in _sessions(reads.history_sessions(lib.db()))
        if (since is None or (r.created and r.created >= since))
        and (until is None or (r.created and r.created <= until))
    ]
    page = rows[offset : offset + max(1, min(limit, MAX_SESSIONS))]
    songs = reads.history_songs(lib.db(), {r.id for r in page})
    return HistoryList(
        total=len(rows),
        offset=offset,
        sessions=[_view(r, songs[r.id], idx) for r in page],
    )


def resolve_session(rows: list[HistoryRow], ref: str) -> HistoryRow:
    """A session by ID, exact name, or date (YYYY-MM-DD) when only one is that day."""
    sessions = _sessions(rows)
    for match in (
        [r for r in sessions if r.id == ref],
        [r for r in sessions if r.name == ref],
        [r for r in sessions if r.created and r.created.isoformat() == ref],
    ):
        if len(match) == 1:
            return match[0]
        if len(match) > 1:
            ids = ", ".join(f"{r.id} ({r.name})" for r in match[:10])
            raise PluginError(
                ErrorCode.INVALID_INPUT, f"{len(match)} sessions match {ref!r}; use an ID: {ids}"
            )
    raise PluginError(ErrorCode.NOT_FOUND, f"no history session {ref!r}; see list_history")


def get_history_tracks(
    rt: Runtime, session: str, offset: int = 0, limit: int | None = None
) -> HistoryTracks:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    row = resolve_session(reads.history_sessions(lib.db()), session)
    songs = reads.history_songs(lib.db(), {row.id})[row.id]
    tracks = [idx.by_id[c] for c in songs if c in idx.by_id]
    page = min(limit or state.config.page_size, state.config.page_size)
    return HistoryTracks(
        session=_view(row, songs, idx),
        total=len(tracks),
        offset=offset,
        tracks=[summary(t) for t in tracks[offset : offset + page]],
    )
