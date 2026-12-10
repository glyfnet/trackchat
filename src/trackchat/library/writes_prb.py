"""Writes through pyrekordbox directly (spec §6.4).

Every function here only changes the session: `execute()` commits once
for the whole plan with `db.commit()` (which also saves
masterPlaylists6.xml) and rolls back on error (D-16). Nothing here calls a
pyrekordbox function that commits internally.
"""

from __future__ import annotations

import datetime
import json
from collections import defaultdict
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from pyrekordbox import Rekordbox6Database
from pyrekordbox.db6 import tables
from pyrekordbox.db6.smartlist import SmartList

from trackchat.core.smart import Raw
from trackchat.errors import ErrorCode, PluginError


def _playlist(db: Rekordbox6Database, pid: str) -> Any:
    pl = db.get_playlist(ID=pid)
    if pl is None:
        raise PluginError(ErrorCode.NOT_FOUND, f"playlist {pid} no longer exists")
    return pl


def _songs(db: Rekordbox6Database, pid: str) -> list[Any]:
    return list(
        db.query(tables.DjmdSongPlaylist)
        .filter(tables.DjmdSongPlaylist.PlaylistID == pid)
        .order_by(tables.DjmdSongPlaylist.TrackNo)
    )


def _renumber(db: Rekordbox6Database, songs: list[Any]) -> None:
    """Set TrackNo to 1..n in the given order, like pyrekordbox's own moves."""
    now = datetime.datetime.now()
    moved = []
    with db.registry.disabled():
        for i, song in enumerate(songs, start=1):
            if song.TrackNo != i:
                song.TrackNo = i
                song.updated_at = now
                moved.append(song)
    if moved:
        db.registry.on_move(moved)


def create_playlist(
    db: Rekordbox6Database, name: str, parent_id: str | None, track_ids: list[str]
) -> int:
    pl = db.create_playlist(name, parent=parent_id)
    for tid in track_ids:
        db.add_to_playlist(pl, tid)
    return max(1, len(track_ids))


def create_folder(db: Rekordbox6Database, name: str, parent_id: str | None) -> int:
    db.create_playlist_folder(name, parent=parent_id)
    return 1


def add_tracks(db: Rekordbox6Database, pid: str, track_ids: list[str], position: int | None) -> int:
    pl = _playlist(db, pid)
    for i, tid in enumerate(track_ids):
        db.add_to_playlist(pl, tid, track_no=None if position is None else position + i)
    return len(track_ids)


def remove_tracks(db: Rekordbox6Database, pid: str, track_ids: list[str]) -> int:
    """Our own removal (spec §6.4 rule 1): delete the rows, then renumber, no commit."""
    remove = set(track_ids)
    keep, removed = [], 0
    for song in _songs(db, pid):
        if str(song.ContentID) in remove:
            db.delete(song)
            removed += 1
        else:
            keep.append(song)
    _renumber(db, keep)
    return removed


def replace_track(db: Rekordbox6Database, pids: list[str], old: str, new: str) -> int:
    """Put `new` where `old` is in each playlist (spec §6.4 rule 7).

    Each entry is removed with our own removal, then `new` is added at the
    same position with pyrekordbox's `add_to_playlist`, which shifts the
    rows after it. Where `new` is already in the playlist, `old` is only
    removed. No commit.
    """
    changed = 0
    for pid in pids:
        songs = _songs(db, pid)
        positions = [i for i, s in enumerate(songs, start=1) if str(s.ContentID) == old]
        if not positions:
            continue
        has_new = any(str(s.ContentID) == new for s in songs)
        remove_tracks(db, pid, [old])
        if not has_new:
            db.add_to_playlist(_playlist(db, pid), new, track_no=positions[0])
        changed += 1
    return changed


def reorder(db: Rekordbox6Database, pid: str, ordered_track_ids: list[str]) -> int:
    by_track: dict[str, list[Any]] = defaultdict(list)
    for song in _songs(db, pid):
        by_track[str(song.ContentID)].append(song)
    ordered = [by_track[tid].pop(0) for tid in ordered_track_ids]
    _renumber(db, ordered)
    return len(ordered)


def rename(db: Rekordbox6Database, pid: str, new_name: str) -> int:
    db.rename_playlist(_playlist(db, pid), new_name)
    return 1


def move(db: Rekordbox6Database, pid: str, parent_id: str | None, position: int | None) -> int:
    db.move_playlist(_playlist(db, pid), parent=parent_id, seq=position)
    return 1


def delete(db: Rekordbox6Database, pid: str) -> int:
    db.delete_playlist(_playlist(db, pid))
    return 1


def _content(db: Rekordbox6Database, tid: str) -> Any:
    content = db.get_content(ID=tid)
    if content is None:
        raise PluginError(ErrorCode.NOT_FOUND, f"track {tid} no longer exists")
    return content


def set_content_ids(db: Rekordbox6Database, column: str, values: dict[str, str | None]) -> int:
    """Point each track's `column` (ColorID, KeyID) at an existing row (spec §6.4 rule 6)."""
    now = datetime.datetime.now()
    for tid, value in values.items():
        content = _content(db, tid)
        setattr(content, column, value)
        content.updated_at = now
    return len(values)


def _artist_id(db: Rekordbox6Database, name: str, cache: dict[str, str]) -> str:
    if name not in cache:
        row = (
            db.query(tables.DjmdArtist)
            .filter(tables.DjmdArtist.Name == name, tables.DjmdArtist.rb_local_deleted == 0)
            .first()
        )
        cache[name] = str(row.ID if row is not None else db.add_artist(name).ID)
    return cache[name]


def set_artists(db: Rekordbox6Database, column: str, names: dict[str, str | None]) -> int:
    """Set RemixerID or OrgArtistID by exact artist name, creating the artist if needed.

    Never renames a shared row, and leaves rows that end up unused (spec §6.4 rule 5).
    """
    now = datetime.datetime.now()
    cache: dict[str, str] = {}
    for tid, name in names.items():
        content = _content(db, tid)
        setattr(content, column, _artist_id(db, name, cache) if name else None)
        content.updated_at = now
    return len(names)


def create_smart(
    db: Rekordbox6Database, name: str, parent_id: str | None, logical: int, raws: list[Raw]
) -> int:
    """A smart playlist from stored-form conditions (core/smart.py converted them)."""
    sl = SmartList(logical_operator=logical)
    for r in raws:
        sl.add_condition(r.property, r.operator, r.value_left, r.value_right, r.unit)
    db.create_smart_playlist(name, sl, parent=parent_id)
    return 1


def _next_seq(db: Rekordbox6Database, parent_id: str) -> int:
    seqs = [
        r.Seq or 0
        for r in db.query(tables.DjmdMyTag).filter(
            tables.DjmdMyTag.ParentID == parent_id, tables.DjmdMyTag.rb_local_deleted == 0
        )
    ]
    return max(seqs, default=0) + 1


def _new_my_tag(db: Rekordbox6Database, name: str, parent_id: str, section: bool) -> str:
    """A section (Attribute 1 under "root") or a tag (Attribute 0), 32-bit ID (survey)."""
    now = datetime.datetime.now()
    row = tables.DjmdMyTag.create(
        ID=str(db.generate_unused_id(tables.DjmdMyTag, is_28_bit=False)),
        Seq=_next_seq(db, parent_id),
        Name=name,
        Attribute=1 if section else 0,
        ParentID=parent_id,
        UUID=str(uuid4()),
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.flush()
    return str(row.ID)


def apply_my_tags(
    db: Rekordbox6Database,
    add: dict[str, list[str]],
    remove: dict[str, list[str]],
    new_section: str | None,
    new_tags: list[str],
    section_id: str | None,
) -> int:
    """Add and remove My Tags on tracks (spec §8.2 `plan_my_tags`, survey "My Tags").

    Tag references in `add` are existing IDs or "new:<name>" for a tag in
    `new_tags`, created in `section_id`, or in a new section `new_section`.
    New track-tag rows match Rekordbox's: uuid4 ID and UUID, NULL TrackNo.
    """
    created: dict[str, str] = {}
    if new_tags:
        parent = _new_my_tag(db, new_section, "root", True) if new_section else section_id
        if parent is None:
            raise PluginError(ErrorCode.INVALID_INPUT, "no section for the new tags")
        for name in new_tags:
            created[f"new:{name}"] = _new_my_tag(db, name, parent, False)
    now = datetime.datetime.now()
    changed: set[str] = set()
    for tid, refs in add.items():
        _content(db, tid)
        for ref in refs:
            row = tables.DjmdSongMyTag.create(
                ID=str(uuid4()),
                MyTagID=created.get(ref, ref),
                ContentID=tid,
                TrackNo=None,
                UUID=str(uuid4()),
                created_at=now,
                updated_at=now,
            )
            db.add(row)
            changed.add(tid)
    for tid, tag_ids in remove.items():
        rows = db.query(tables.DjmdSongMyTag).filter(
            tables.DjmdSongMyTag.ContentID == tid,
            tables.DjmdSongMyTag.MyTagID.in_(tag_ids),
        )
        for row in rows:
            db.delete(row)
            changed.add(tid)
    return len(changed)


def remove_cues(db: Rekordbox6Database, cue_ids: dict[str, list[str]]) -> int:
    """Delete cues and keep each track's `contentCue` JSON in step (survey, "Cues").

    `cue_ids` maps track ID -> cue IDs to delete. Rekordbox deletes cue rows
    outright and writes `contentCue.Cues` as compact JSON of the remaining
    cues with `rb_cue_count`; a track left with no cues loses its row. No commit.
    """
    now = datetime.datetime.now()
    changed = 0
    for tid, ids in cue_ids.items():
        gone = set(ids)
        rows = db.query(tables.DjmdCue).filter(
            tables.DjmdCue.ContentID == tid, tables.DjmdCue.ID.in_(list(gone))
        )
        found = 0
        for row in rows:
            db.delete(row)
            found += 1
        if found != len(gone):
            raise PluginError(ErrorCode.PLAN_STALE, f"cues on track {tid} changed since planning")
        for cc in db.query(tables.ContentCue).filter(tables.ContentCue.ContentID == tid):
            entries = [e for e in json.loads(cc.Cues or "[]") if str(e.get("ID")) not in gone]
            if entries:
                cc.Cues = json.dumps(entries, separators=(",", ":"), ensure_ascii=False)
                cc.rb_cue_count = len(entries)
                cc.updated_at = now
            else:
                db.delete(cc)
        changed += 1
    return changed


def _json_time(t: datetime.datetime) -> str:
    """The contentCue JSON's UTC timestamp form, "2026-12-10T05:14:05.326+00:00"
    (survey, "Cues"); rows get theirs from pyrekordbox's DateTime column."""
    utc = t.astimezone(datetime.UTC)
    return f"{utc:%Y-%m-%dT%H:%M:%S}.{utc.microsecond // 1000:03d}+00:00"


#: The contentCue JSON's key order; NULL columns are left out (survey, "Cues").
_JSON_KEYS = (
    "ID",
    "ContentID",
    "ContentUUID",
    "InMsec",
    "InFrame",
    "InMpegFrame",
    "InMpegAbs",
    "OutMsec",
    "OutFrame",
    "OutMpegFrame",
    "OutMpegAbs",
    "Kind",
    "Color",
    "ColorTableIndex",
    "ActiveLoop",
    "Comment",
    "BeatLoopSize",
    "CueMicrosec",
    "UUID",
    "created_at",
    "updated_at",
)


@dataclass(frozen=True)
class CueRow:
    """A point cue to add. `kind` 0 is a memory cue, 1-3 and 5-9 hot cues A-H.
    `colour` is the memory cue `Color` (0-7) or the hot cue `ColorTableIndex`."""

    kind: int
    in_ms: int
    in_frame: int
    comment: str
    colour: int | None = None


def _colour_columns(kind: int, colour: int | None) -> dict[str, int | None]:
    """Color, ColorTableIndex and ActiveLoop for a cue's type and colour: Rekordbox's
    own shapes for plain cues, the community-reported ones for coloured cues."""
    if colour is None:
        return {"Color": -1, "ColorTableIndex": None, "ActiveLoop": None}
    if kind == 0:
        return {"Color": colour, "ColorTableIndex": 0, "ActiveLoop": None}
    return {"Color": -1, "ColorTableIndex": colour, "ActiveLoop": 0}


def _json_entry(values: dict[str, Any]) -> dict[str, Any]:
    return {k: values[k] for k in _JSON_KEYS if values.get(k) is not None}


def _content_cue(db: Rekordbox6Database, tid: str, now: datetime.datetime) -> Any:
    rows = list(db.query(tables.ContentCue).filter(tables.ContentCue.ContentID == tid))
    if rows:
        return rows[0]
    cc = tables.ContentCue.create(
        ID=str(uuid4()), ContentID=tid, UUID=str(uuid4()), Cues="[]", created_at=now
    )
    db.add(cc)
    return cc


def _save_json(cc: Any, entries: list[dict[str, Any]], now: datetime.datetime) -> None:
    cc.Cues = json.dumps(entries, separators=(",", ":"), ensure_ascii=False)
    cc.rb_cue_count = len(entries)
    cc.updated_at = now


def add_cues(db: Rekordbox6Database, cues: dict[str, list[CueRow]]) -> int:
    """Add point cues and keep each track's `contentCue` JSON in step (survey, "Cues").

    Rows copy the shape Rekordbox gives a cue it sets: OutMsec -1, the MPEG and
    Out frames 0, NULL BeatLoopSize and CueMicrosec, and colour columns from
    `_colour_columns`. JSON entries are appended: Rekordbox keeps the JSON in
    creation order. No commit. Returns the number of tracks changed.
    """
    now = datetime.datetime.now(datetime.UTC)
    json_time = _json_time(now)
    changed = 0
    for tid, new in cues.items():
        content = db.get_content(ID=tid)
        if content is None:
            raise PluginError(ErrorCode.PLAN_STALE, f"track {tid} no longer exists")
        entries: list[dict[str, Any]] = []
        for cue in new:
            values: dict[str, Any] = {
                "ID": str(db.generate_unused_id(tables.DjmdCue, is_28_bit=False)),
                "ContentID": tid,
                "ContentUUID": content.UUID,
                "InMsec": cue.in_ms,
                "InFrame": cue.in_frame,
                "InMpegFrame": 0,
                "InMpegAbs": 0,
                "OutMsec": -1,
                "OutFrame": 0,
                "OutMpegFrame": 0,
                "OutMpegAbs": 0,
                "Kind": cue.kind,
                **_colour_columns(cue.kind, cue.colour),
                "Comment": cue.comment,
                "UUID": str(uuid4()),
            }
            db.add(tables.DjmdCue.create(**values, created_at=now, updated_at=now))
            db.session.flush()  # so the next generate_unused_id sees this ID
            entries.append(
                _json_entry({**values, "created_at": json_time, "updated_at": json_time})
            )
        cc = _content_cue(db, tid, now)
        _save_json(cc, json.loads(cc.Cues or "[]") + entries, now)
        content.updated_at = now  # Rekordbox stamps the track too
        changed += 1
    return changed


def set_cue_colours(db: Rekordbox6Database, colours: dict[str, dict[str, int]]) -> int:
    """Colour existing point cues: track ID -> {cue ID: colour}, the colour as in
    `CueRow`. Row and JSON entry change together. No commit. Returns tracks changed."""
    now = datetime.datetime.now(datetime.UTC)
    json_time = _json_time(now)
    for tid, by_cue in colours.items():
        found = 0
        for row in db.query(tables.DjmdCue).filter(
            tables.DjmdCue.ContentID == tid, tables.DjmdCue.ID.in_(list(by_cue))
        ):
            for col, value in _colour_columns(int(row.Kind), by_cue[str(row.ID)]).items():
                setattr(row, col, value)
            row.updated_at = now
            found += 1
        if found != len(by_cue):
            raise PluginError(ErrorCode.PLAN_STALE, f"cues on track {tid} changed since planning")
        cc = _content_cue(db, tid, now)
        entries = []
        for e in json.loads(cc.Cues or "[]"):
            colour = by_cue.get(str(e.get("ID")))
            if colour is not None:
                e = _json_entry(
                    {**e, **_colour_columns(int(e["Kind"]), colour), "updated_at": json_time}
                )
            entries.append(e)
        _save_json(cc, entries, now)
    return len(colours)


def merge_into(
    db: Rekordbox6Database,
    keep: str,
    copies: list[str],
    playlists: list[str],
    tag_ids: list[str],
    rating: int | None,
    play_count: int | None,
) -> None:
    """The library side of merging duplicates (spec §9.16), before the copies are removed.

    Puts `keep` where each copy is in `playlists`, gives it `tag_ids`, moves the
    copies' play history to it, and sets its rating and play count. No commit.
    """
    for old in copies:
        replace_track(db, playlists, old, keep)
    now = datetime.datetime.now()
    for tag in tag_ids:
        db.add(
            tables.DjmdSongMyTag.create(
                ID=str(uuid4()),
                MyTagID=tag,
                ContentID=keep,
                TrackNo=None,
                UUID=str(uuid4()),
                created_at=now,
                updated_at=now,
            )
        )
    for row in db.query(tables.DjmdSongHistory).filter(
        tables.DjmdSongHistory.ContentID.in_(copies)
    ):
        row.ContentID = keep
        row.updated_at = now
    content = db.get_content(ID=keep)
    if content is None:
        raise PluginError(ErrorCode.PLAN_STALE, f"track {keep} no longer exists")
    if rating is not None:
        content.Rating = rating
    if play_count is not None:
        content.DJPlayCount = play_count
