"""Reads the index does not hold: smart-playlist members and per-track extras."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from pyrekordbox import Rekordbox6Database
from sqlalchemy import text

from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library.index import parse_date


def smart_members(db: Rekordbox6Database, playlist_id: str, name: str) -> frozenset[str]:
    """Track IDs a smart playlist matches now (may include tombstones; callers intersect)."""
    playlist = db.get_playlist(ID=playlist_id)
    try:
        return frozenset(str(c.ID) for c in db.get_playlist_contents(playlist).all())
    except AttributeError as exc:
        # pyrekordbox 0.4.4 cannot evaluate IN_LAST on string date columns (survey).
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"smart playlist {name!r} uses an 'in the last' date condition, which cannot be "
            "evaluated yet; search with added_after instead",
        ) from exc


@dataclass(frozen=True)
class TrackExtras:
    hot_cue_count: int
    memory_cue_count: int
    history_count: int
    last_played: date | None


def track_extras(db: Rekordbox6Database, track_id: str) -> TrackExtras:
    """Cue counts (Kind 0 = memory cue, else hot cue number) and play history."""
    s = db.session
    hot, memory = s.execute(
        text(
            "SELECT COALESCE(SUM(Kind != 0), 0), COALESCE(SUM(Kind = 0), 0) FROM djmdCue "
            "WHERE ContentID = :id AND COALESCE(rb_local_deleted, 0) = 0"
        ),
        {"id": track_id},
    ).one()
    count, last = s.execute(
        text(
            "SELECT COUNT(*), MAX(h.DateCreated) FROM djmdSongHistory sh "
            "LEFT JOIN djmdHistory h ON h.ID = sh.HistoryID "
            "WHERE sh.ContentID = :id AND COALESCE(sh.rb_local_deleted, 0) = 0"
        ),
        {"id": track_id},
    ).one()
    return TrackExtras(int(hot), int(memory), int(count), parse_date(last))
