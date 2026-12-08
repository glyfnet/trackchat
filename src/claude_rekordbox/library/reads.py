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


@dataclass(frozen=True)
class MyTagRow:
    id: str
    name: str
    parent_id: str
    is_section: bool
    seq: int
    track_count: int


def my_tag_rows(db: Rekordbox6Database) -> list[MyTagRow]:
    """Every live My Tag row with the number of live tracks carrying it."""
    rows = db.session.execute(
        text(
            "SELECT mt.ID, mt.Name, mt.ParentID, mt.Attribute, mt.Seq, "
            "  (SELECT COUNT(*) FROM djmdSongMyTag smt "
            "   JOIN djmdContent c ON c.ID = smt.ContentID "
            "   WHERE smt.MyTagID = mt.ID AND COALESCE(smt.rb_local_deleted, 0) = 0 "
            "     AND COALESCE(c.rb_local_deleted, 0) = 0 AND COALESCE(c.ServiceID, 0) = 0) "
            "FROM djmdMyTag mt WHERE COALESCE(mt.rb_local_deleted, 0) = 0"
        )
    ).all()
    return [
        MyTagRow(
            id=str(r[0]),
            name=r[1] or "",
            parent_id=str(r[2] or "root"),
            is_section=int(r[3] or 0) == 1,
            seq=int(r[4] or 0),
            track_count=int(r[5]),
        )
        for r in rows
    ]


@dataclass(frozen=True)
class LookupRow:
    id: str
    name: str
    uses: int  # live tracks pointing at the row


def _lookup(db: Rekordbox6Database, table: str, name_col: str, fk: str) -> list[LookupRow]:
    rows = db.session.execute(
        text(
            f"SELECT t.ID, t.{name_col}, "
            f"  (SELECT COUNT(*) FROM djmdContent c WHERE c.{fk} = t.ID "
            "     AND COALESCE(c.rb_local_deleted, 0) = 0) "
            f"FROM {table} t WHERE COALESCE(t.rb_local_deleted, 0) = 0"
        )
    ).all()
    return [LookupRow(str(r[0]), r[1] or "", int(r[2])) for r in rows]


def colour_rows(db: Rekordbox6Database) -> list[LookupRow]:
    """djmdColor rows; the name is in `Commnt` (survey)."""
    return _lookup(db, "djmdColor", "Commnt", "ColorID")


def key_rows(db: Rekordbox6Database) -> list[LookupRow]:
    """djmdKey rows, whatever their notation (survey, `ScaleName`)."""
    return _lookup(db, "djmdKey", "ScaleName", "KeyID")


def artist_state(db: Rekordbox6Database, name: str) -> tuple[bool, bool]:
    """(a live artist row has exactly this name, only a deleted one does)."""
    live, dead = db.session.execute(
        text(
            "SELECT COALESCE(SUM(COALESCE(rb_local_deleted, 0) = 0), 0), "
            "COALESCE(SUM(rb_local_deleted = 1), 0) FROM djmdArtist WHERE Name = :n"
        ),
        {"n": name},
    ).one()
    return int(live) > 0, int(live) == 0 and int(dead) > 0
