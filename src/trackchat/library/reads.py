"""Reads the index does not hold: smart-playlist members, per-track extras, lookups."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pyrekordbox import Rekordbox6Database
from pyrekordbox.db6.smartlist import SmartList
from pyrekordbox.db6.tables import DjmdContent
from sqlalchemy import text

from trackchat.core import smart
from trackchat.core.cues import Cue
from trackchat.core.smart import Raw
from trackchat.errors import PluginError
from trackchat.library.index import parse_date


def smart_conditions(db: Rekordbox6Database, playlist_id: str) -> tuple[int, list[Raw]]:
    """A smart playlist's logical operator (1 all, 2 any) and its stored conditions."""
    playlist = db.get_playlist(ID=playlist_id)
    sl = SmartList()
    sl.parse(playlist.SmartList)
    return sl.logical_operator, [
        Raw(str(c.property), int(c.operator), str(c.value_left), str(c.value_right), str(c.unit))
        for c in sl.conditions
    ]


def _smart_list(logical: int, raws: list[Raw]) -> SmartList:
    sl = SmartList(logical_operator=logical)
    for r in raws:
        sl.add_condition(r.property, r.operator, r.value_left, r.value_right, r.unit)
    return sl


def _in_last_ids(db: Rekordbox6Database, raw: Raw, today: date) -> set[str]:
    column = smart.DATE_COLUMNS[raw.property]
    rows = db.session.execute(text(f"SELECT ID, {column} FROM djmdContent"))
    negate = raw.operator == smart.OPERATORS["not_in_last"]
    n = int(raw.value_left)
    return {str(i) for i, v in rows if smart.in_last(parse_date(v), today, n, raw.unit, negate)}


def evaluate_smart(
    db: Rekordbox6Database, logical: int, raws: list[Raw], today: date | None = None
) -> frozenset[str]:
    """Track IDs matching the conditions now (may include tombstones; callers intersect).

    pyrekordbox's `filter_clause` handles every condition except IN_LAST and
    NOT_IN_LAST, which crash on its string date columns (survey). Those are
    evaluated here and combined with the rest by the list's AND/OR.
    """
    today = today or date.today()
    dated = [r for r in raws if r.operator in smart.IN_LAST_OPS]
    rest = [r for r in raws if r.operator not in smart.IN_LAST_OPS]
    sets: list[set[str]] = []
    if rest or not dated:
        clause = _smart_list(logical, rest).filter_clause()
        sets.append({str(r[0]) for r in db.query(DjmdContent.ID).filter(clause)})
    sets += [_in_last_ids(db, r, today) for r in dated]
    if logical == smart.LOGICAL_ANY:
        return frozenset(set().union(*sets))
    return frozenset(set.intersection(*sets))


def smart_members(db: Rekordbox6Database, playlist_id: str, name: str) -> frozenset[str]:
    """Track IDs a smart playlist matches now (may include tombstones; callers intersect)."""
    logical, raws = smart_conditions(db, playlist_id)
    try:
        return evaluate_smart(db, logical, raws)
    except PluginError as exc:
        raise PluginError(exc.code, f"smart playlist {name!r}: {exc.message}") from exc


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


def song_tags(db: Rekordbox6Database, track_ids: list[str]) -> dict[str, set[str]]:
    """Track ID -> the My Tag IDs it carries (live rows only)."""
    out: dict[str, set[str]] = {t: set() for t in track_ids}
    want = set(track_ids)
    rows = db.session.execute(
        text("SELECT ContentID, MyTagID FROM djmdSongMyTag WHERE COALESCE(rb_local_deleted, 0) = 0")
    )
    for cid, tid in rows:
        if str(cid) in want:
            out[str(cid)].add(str(tid))
    return out


def share_files(db: Rekordbox6Database, track_ids: list[str]) -> list[str]:
    """The `share/` files a remove, relink or convert can delete or rewrite (D-19).

    Each track's ANLZ directory (`AnalysisDataPath`'s folder) and its artwork
    (`ImagePath` plus the `_m` and `_s` sizes), as RBE's remove finds them.
    Only existing files inside the share folder are returned.
    """
    share = Path(db.share_directory).resolve()
    want = set(track_ids)
    out: set[Path] = set()
    rows = db.session.execute(text("SELECT ID, AnalysisDataPath, ImagePath FROM djmdContent"))
    for tid, analysis, image in rows:
        if str(tid) not in want:
            continue
        if analysis:
            folder = (share / Path(str(analysis).strip("\\/")).parent).resolve()
            if folder.is_relative_to(share) and folder != share and folder.is_dir():
                out.update(p for p in folder.rglob("*") if p.is_file())
        if image:
            art = (share / str(image).strip("\\/")).resolve()
            if art.is_relative_to(share) and art != share:
                for name in (art.name, f"{art.stem}_m{art.suffix}", f"{art.stem}_s{art.suffix}"):
                    if (art.parent / name).is_file():
                        out.add(art.parent / name)
    return sorted(str(p) for p in out)


def analysis_paths(db: Rekordbox6Database, track_ids: list[str]) -> dict[str, Path]:
    """Track ID -> its `.DAT` analysis file, for tracks whose file exists inside
    the share folder (survey, "Analysis files")."""
    share = Path(db.share_directory).resolve()
    want = set(track_ids)
    out: dict[str, Path] = {}
    rows = db.session.execute(text("SELECT ID, AnalysisDataPath FROM djmdContent"))
    for tid, analysis in rows:
        if str(tid) not in want or not analysis:
            continue
        dat = (share / str(analysis).strip("\\/")).resolve()
        if dat.is_relative_to(share) and dat.is_file():
            out[str(tid)] = dat
    return out


def cue_counts(db: Rekordbox6Database, track_ids: list[str]) -> dict[str, int]:
    """Track ID -> live memory and hot cues (`djmdCue`, survey "Cues")."""
    want = set(track_ids)
    out: dict[str, int] = dict.fromkeys(track_ids, 0)
    rows = db.session.execute(
        text("SELECT ContentID FROM djmdCue WHERE COALESCE(rb_local_deleted, 0) = 0")
    )
    for (cid,) in rows:
        if str(cid) in want:
            out[str(cid)] += 1
    return out


def cue_rows(db: Rekordbox6Database, track_ids: list[str] | None = None) -> list[Cue]:
    """Live cues of live tracks (`djmdCue`, survey "Cues"); all tracks when None."""
    rows = db.session.execute(
        text(
            "SELECT q.ID, q.ContentID, q.Kind, q.InMsec, q.OutMsec, q.Comment, "
            "q.ColorTableIndex, q.Color FROM djmdCue q JOIN djmdContent c ON c.ID = q.ContentID "
            "WHERE COALESCE(q.rb_local_deleted, 0) = 0 AND COALESCE(c.rb_local_deleted, 0) = 0"
        )
    )
    want = None if track_ids is None else set(track_ids)
    return [
        Cue(
            id=str(r[0]),
            track_id=str(r[1]),
            kind=int(r[2] or 0),
            in_ms=int(r[3] or 0),
            out_ms=int(r[4] if r[4] is not None else -1),
            comment=str(r[5] or ""),
            colour=None if r[6] is None else int(r[6]),
            color=None if r[7] is None else int(r[7]),
        )
        for r in rows
        if want is None or str(r[1]) in want
    ]


def history_entries(db: Rekordbox6Database, track_ids: list[str]) -> int:
    """How many live play-history rows the tracks have."""
    want = set(track_ids)
    rows = db.session.execute(
        text("SELECT ContentID FROM djmdSongHistory WHERE COALESCE(rb_local_deleted, 0) = 0")
    )
    return sum(1 for (cid,) in rows if str(cid) in want)


def file_sizes(db: Rekordbox6Database) -> dict[str, int]:
    """Live track ID -> `FileSize` as Rekordbox stored it (0 when unknown)."""
    rows = db.session.execute(
        text("SELECT ID, FileSize FROM djmdContent WHERE COALESCE(rb_local_deleted, 0) = 0")
    )
    return {str(i): int(n or 0) for i, n in rows}


@dataclass(frozen=True)
class HistoryRow:
    id: str
    name: str
    parent_id: str
    is_folder: bool  # Rekordbox groups sessions in year and month folders
    created: date | None
    seq: int


def history_sessions(db: Rekordbox6Database) -> list[HistoryRow]:
    """Live `djmdHistory` rows: Attribute 1 is a folder, 0 a session (survey "History")."""
    rows = db.session.execute(
        text(
            "SELECT ID, Name, ParentID, Attribute, DateCreated, Seq FROM djmdHistory "
            "WHERE COALESCE(rb_local_deleted, 0) = 0"
        )
    )
    return [
        HistoryRow(
            id=str(i),
            name=str(name or ""),
            parent_id=str(parent or "root"),
            is_folder=attr == 1,
            created=parse_date(created),
            seq=int(seq or 0),
        )
        for i, name, parent, attr, created, seq in rows
    ]


def history_songs(db: Rekordbox6Database, session_ids: set[str]) -> dict[str, list[str]]:
    """Session ID -> track IDs in play order (`djmdSongHistory.TrackNo`)."""
    out: dict[str, list[tuple[int, str]]] = {s: [] for s in session_ids}
    rows = db.session.execute(
        text(
            "SELECT HistoryID, ContentID, TrackNo FROM djmdSongHistory "
            "WHERE COALESCE(rb_local_deleted, 0) = 0"
        )
    )
    for hid, cid, no in rows:
        if str(hid) in out:
            out[str(hid)].append((int(no or 0), str(cid)))
    return {s: [cid for _, cid in sorted(v)] for s, v in out.items()}


def played_since(db: Rekordbox6Database, sessions: list[HistoryRow], since: date) -> frozenset[str]:
    """Track IDs in any session created on or after `since`."""
    ids = {s.id for s in sessions if not s.is_folder and s.created and s.created >= since}
    if not ids:
        return frozenset()
    return frozenset(c for songs in history_songs(db, ids).values() for c in songs)
