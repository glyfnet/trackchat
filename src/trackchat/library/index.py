"""Build the in-memory track index from the read handle (spec §6.3, D-06).

One joined Core SQL query (no ORM objects, so nothing is tracked or cached
by the identity map), plus My Tag and playlist membership. All value
conversions live here.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from trackchat.core.keys import parse_key
from trackchat.core.textsearch import TextIndex
from trackchat.core.track import (
    FILE_TYPES,
    IndexedTrack,
    PlaylistInfo,
    PlaylistKind,
    playlist_paths,
)

log = logging.getLogger(__name__)

LIVE = "COALESCE({t}.rb_local_deleted, 0) = 0"
SPECIAL_PLAYLIST_IDS = ("100000", "200000")
_KINDS: dict[int, PlaylistKind] = {0: "playlist", 1: "folder", 4: "smart"}

_TRACKS_SQL = f"""
SELECT c.ID, c.Title, a.Name, al.Name, g.Name, l.Name, c.Commnt, comp.Name, rem.Name,
       org.Name, c.BPM, k.ScaleName, c.Rating, col.Commnt, c.FileType, c.Analysed,
       c.StockDate, c.DJPlayCount, c.Length, c.FolderPath, c.DateCreated, c.ISRC,
       c.ReleaseYear, c.TrackNo, c.DiscNo, c.BitRate, c.SampleRate
FROM djmdContent c
LEFT JOIN djmdArtist a ON a.ID = c.ArtistID
LEFT JOIN djmdAlbum al ON al.ID = c.AlbumID
LEFT JOIN djmdGenre g ON g.ID = c.GenreID
LEFT JOIN djmdLabel l ON l.ID = c.LabelID
LEFT JOIN djmdArtist comp ON comp.ID = c.ComposerID
LEFT JOIN djmdArtist rem ON rem.ID = c.RemixerID
LEFT JOIN djmdArtist org ON org.ID = c.OrgArtistID
LEFT JOIN djmdKey k ON k.ID = c.KeyID
LEFT JOIN djmdColor col ON col.ID = c.ColorID
WHERE {LIVE.format(t="c")} AND COALESCE(c.ServiceID, 0) = 0
"""


@dataclass
class LibraryIndex:
    tracks: tuple[IndexedTrack, ...]
    by_id: dict[str, IndexedTrack]
    playlists: dict[str, PlaylistInfo]
    paths: dict[str, str]
    #: Playlist ID -> live track IDs in TrackNo order (regular playlists only).
    playlist_tracks: dict[str, list[str]]
    my_tag_names: frozenset[str]
    unparsed_keys: int
    build_seconds: float = 0.0
    children: dict[str, list[str]] = field(default_factory=dict)
    _text: TextIndex | None = field(default=None, repr=False, compare=False)

    def text_index(self) -> TextIndex:
        """The `fuzzy_text` index (spec §9.9), built on first use and kept with this index."""
        if self._text is None:
            self._text = TextIndex(self.tracks)
        return self._text


def parse_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def build_index(session: Session) -> LibraryIndex:
    started = time.perf_counter()

    def rows(sql: str) -> list[Any]:
        return list(session.execute(text(sql)).all())

    playlists: dict[str, PlaylistInfo] = {}
    for pid, name, parent, attr, seq in rows(
        f"SELECT ID, Name, ParentID, Attribute, Seq FROM djmdPlaylist p WHERE {LIVE.format(t='p')}"
    ):
        if str(pid) in SPECIAL_PLAYLIST_IDS or _int(attr) not in _KINDS:
            continue
        playlists[str(pid)] = PlaylistInfo(
            id=str(pid),
            name=name or "",
            parent_id=str(parent or "root"),
            kind=_KINDS[int(attr)],
            seq=_int(seq) or 0,
        )
    children: dict[str, list[str]] = defaultdict(list)
    for pl in sorted(playlists.values(), key=lambda p: (p.seq, p.id)):
        children[pl.parent_id].append(pl.id)

    memberships: dict[str, list[tuple[int, str]]] = defaultdict(list)
    track_playlists: dict[str, list[str]] = defaultdict(list)
    for cid, pid, no in rows(
        "SELECT ContentID, PlaylistID, TrackNo FROM djmdSongPlaylist sp "
        f"WHERE {LIVE.format(t='sp')}"
    ):
        if str(pid) in playlists:
            memberships[str(pid)].append((_int(no) or 0, str(cid)))
            track_playlists[str(cid)].append(str(pid))

    tags: dict[str, list[str]] = defaultdict(list)
    for cid, name in rows(
        "SELECT smt.ContentID, mt.Name FROM djmdSongMyTag smt "
        "JOIN djmdMyTag mt ON mt.ID = smt.MyTagID "
        f"WHERE {LIVE.format(t='smt')} AND {LIVE.format(t='mt')}"
    ):
        tags[str(cid)].append(name or "")
    tag_names = frozenset(
        r[0]
        for r in rows(
            f"SELECT Name FROM djmdMyTag mt WHERE Attribute = 0 AND {LIVE.format(t='mt')}"
        )
        if r[0]
    )

    tracks: list[IndexedTrack] = []
    unparsed = 0
    for r in rows(_TRACKS_SQL):
        tid = str(r[0])
        key_name = r[11]
        key = parse_key(key_name)
        if key_name and key is None:
            unparsed += 1
        bpm = _int(r[10])
        tracks.append(
            IndexedTrack(
                id=tid,
                title=r[1] or "",
                artist=r[2] or "",
                album=r[3] or "",
                genre=r[4] or "",
                label=r[5] or "",
                comment=r[6] or "",
                composer=r[7] or "",
                remixer=r[8] or "",
                original_artist=r[9] or "",
                bpm=bpm / 100 if bpm else None,
                key=key,
                key_name=key_name,
                rating=_int(r[12]) or 0,
                colour=r[13] or None,
                my_tags=tuple(sorted(tags.get(tid, ()))),
                playlist_ids=tuple(track_playlists.get(tid, ())),
                format=FILE_TYPES.get(_int(r[14]) or -1, "unknown"),
                analysed=bool(_int(r[15])),
                added=parse_date(r[16]),
                play_count=_int(r[17]) or 0,
                length_s=_int(r[18]) or 0,
                path=r[19] or "",
                file_created=parse_date(r[20]),
                isrc=r[21] or "",
                release_year=_int(r[22]) or None,
                track_no=_int(r[23]) or None,
                disc_no=_int(r[24]) or None,
                bitrate=_int(r[25]) or None,
                sample_rate=_int(r[26]) or None,
            ).with_search_fields()
        )

    by_id = {t.id: t for t in tracks}
    playlist_tracks = {
        pid: [cid for _, cid in sorted(items) if cid in by_id] for pid, items in memberships.items()
    }
    elapsed = time.perf_counter() - started
    log.info("index built: %d tracks in %.3f s", len(tracks), elapsed)
    return LibraryIndex(
        tracks=tuple(tracks),
        by_id=by_id,
        playlists=playlists,
        paths=playlist_paths(playlists),
        playlist_tracks=playlist_tracks,
        my_tag_names=tag_names,
        unparsed_keys=unparsed,
        build_seconds=elapsed,
        children=dict(children),
    )
