"""Build the test fixture from the local Rekordbox library (spec §12.1, FR-70 to FR-74).

Reads only: the library files are copied to a temporary folder and only the
copy is opened (FR-71). Writes, all git-ignored (FR-72):

- tests/fixtures/master.db             unencrypted sample of N tracks
- tests/fixtures/masterPlaylists6.xml  only the playlists that were kept
- tests/fixtures/manifest.json         seed, versions, schema hash, counts (FR-73)
- tests/fixtures/share/PIONEER/USBANLZ/ the sampled tracks' analysis files
                                       (.DAT, .EXT), copied read-only (T38)

Usage: uv run python scripts/make_fixture.py [--source DIR] [--seed 1] [-n 50]

DIR is the folder holding master.db. Without it, the library Rekordbox
itself uses is found through pyrekordbox's config. If there is no library,
the script prints a notice and exits 0, so `make setup` still succeeds.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "tests" / "fixtures"
LIBRARY_FILES = ("master.db", "master.db-wal", "master.db-shm", "masterPlaylists6.xml")
SPECIAL_PLAYLIST_IDS = ("100000", "200000")

#: Copied whole: small reference tables (spec §12.1 step 4).
FULL_TABLES = (
    "agentRegistry",
    "djmdProperty",
    "djmdKey",
    "djmdColor",
    "djmdCategory",
    "djmdMenuItems",
    "djmdSort",
    "djmdMyTag",
    "djmdDevice",
)
#: Child tables copied for the chosen tracks, keyed by ContentID.
CONTENT_CHILD_TABLES = (
    "djmdCue",
    "contentCue",
    "contentFile",
    "djmdSongMyTag",
    "djmdSongHistory",
    "djmdMixerParam",
    "djmdActiveCensor",
    "contentActiveCensor",
)
#: DjmdContent columns that point at djmdArtist.
ARTIST_COLUMNS = ("ArtistID", "RemixerID", "OrgArtistID", "ComposerID")


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# --- choosing tracks (pure) --------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    """What the chooser needs to know about one track."""

    id: str
    file_type: int
    rating: int
    key_id: str
    bpm: int
    has_cues: bool
    has_history: bool
    in_playlist: bool
    my_tagged: bool
    dup_key: str
    deleted: bool = False
    has_memory_cue: bool = False  # a djmdCue row with Kind 0 (T38)
    has_recent_cue: bool = False  # one of the three newest cue rows (T39)


@dataclass
class Choice:
    ids: list[str] = field(default_factory=list)
    roles: dict[str, list[str]] = field(default_factory=dict)

    def take(self, role: str, track_id: str) -> None:
        if track_id not in self.ids:
            self.ids.append(track_id)
        self.roles.setdefault(role, [])
        if track_id not in self.roles[role]:
            self.roles[role].append(track_id)


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text).strip()


def choose_tracks(
    cands: Sequence[Candidate],
    smart_matches: dict[str, set[str]],
    n: int,
    seed: int,
) -> Choice:
    """Pick about n tracks: coverage first, then random fill (spec §12.1 step 2).

    Deterministic for a given seed and input (FR-74). Coverage may push the
    total past n; it is never cut to fit.
    """
    rng = random.Random(seed)
    tombstones = sorted((c for c in cands if c.deleted), key=lambda c: c.id)
    cands = [c for c in cands if not c.deleted]
    by_id = {c.id: c for c in cands}
    ordered = sorted(cands, key=lambda c: c.id)
    choice = Choice()

    def pick(role: str, pool: Iterable[Candidate], want: int) -> None:
        pool = list(pool)
        have = [c for c in pool if c.id in choice.ids]
        for c in have[:want]:
            choice.take(role, c.id)
        rest = [c for c in pool if c.id not in choice.ids]
        rng.shuffle(rest)
        for c in rest[: max(0, want - len(have))]:
            choice.take(role, c.id)

    def one_per(role: str, attr: str) -> None:
        values = sorted({getattr(c, attr) for c in ordered})
        for v in values:
            pick(f"{role}:{v}", (c for c in ordered if getattr(c, attr) == v), 1)

    one_per("file_type", "file_type")
    one_per("rating", "rating")
    one_per("key", "key_id")
    pick("soft_deleted", tombstones, 2)
    pick("my_tagged", (c for c in ordered if c.my_tagged), max(3, sum(c.my_tagged for c in cands)))
    pick("in_playlist", (c for c in ordered if c.in_playlist), 5)
    pick("cues", (c for c in ordered if c.has_cues), 3)
    pick("memory_cue", (c for c in ordered if c.has_memory_cue), 3)
    pick("recent_cue", (c for c in ordered if c.has_recent_cue), 3)
    pick("history", (c for c in ordered if c.has_history), 2)
    pick("bpm_zero", (c for c in ordered if c.bpm == 0), 1)
    pick("no_key", (c for c in ordered if c.key_id in ("", "0")), 1)

    dups: dict[str, list[Candidate]] = {}
    for c in ordered:
        if c.dup_key:
            dups.setdefault(c.dup_key, []).append(c)
    pairs = sorted((k for k, v in dups.items() if len(v) > 1))
    if pairs:
        for c in dups[rng.choice(pairs)][:2]:
            choice.take("duplicate_pair", c.id)

    for pl_id in sorted(smart_matches):
        matches = sorted(m for m in smart_matches[pl_id] if m in by_id)
        if matches and not any(m in choice.ids for m in matches):
            choice.take(f"smart:{pl_id}", rng.choice(matches))
        else:
            for m in matches:
                if m in choice.ids:
                    choice.take(f"smart:{pl_id}", m)
                    break

    rest = [c.id for c in ordered if c.id not in choice.ids]
    rng.shuffle(rest)
    live = len(choice.ids) - len(choice.roles.get("soft_deleted", []))
    for track_id in rest[: max(0, n - live)]:
        choice.take("random", track_id)
    return choice


def filter_playlist_xml(xml_text: str, keep_ids: set[str]) -> str:
    """Keep only NODEs whose hex Id is a kept playlist ID (spec §12.1 step 5)."""
    root = ET.fromstring(xml_text)
    for parent in root.iter():
        for node in list(parent):
            if node.tag == "NODE" and str(int(node.get("Id", "0"), 16)) not in keep_ids:
                parent.remove(node)
    body = ET.tostring(root, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n\n' + body + "\n"


def schema_hash(conn: sqlite3.Connection) -> str:
    rows: list[str] = []
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    for t in tables:
        rows += [f"{t}.{c[1]}:{c[2]}" for c in conn.execute(f'PRAGMA table_info("{t}")')]
    return hashlib.sha256("\n".join(sorted(rows)).encode()).hexdigest()


# --- I/O ---------------------------------------------------------------------


def default_source() -> Path | None:
    from pyrekordbox.config import get_config

    for section in ("rekordbox7", "rekordbox6"):
        conf = get_config(section) or {}
        if conf.get("db_path"):
            return Path(conf["db_path"]).parent
    return None


def snapshot(src: Path) -> list[tuple[str, int, int]]:
    out = []
    for name in LIBRARY_FILES:
        p = src / name
        if p.exists():
            st = p.stat()
            out.append((name, st.st_mtime_ns, st.st_size))
    return out


def copy_library(src: Path, dst: Path) -> None:
    """Copy the library files together; retry once if they change meanwhile (FR-71)."""
    for attempt in (1, 2):
        before = snapshot(src)
        for name in LIBRARY_FILES:
            if (src / name).exists():
                shutil.copy2(src / name, dst / name)
        if snapshot(src) == before:
            return
        log(f"library changed during copy (attempt {attempt})")
    log("warning: the library kept changing; the fixture may be inconsistent")


def decrypt(src_copy: Path, plain: Path) -> None:
    from pyrekordbox import Rekordbox6Database

    db = Rekordbox6Database(path=src_copy / "master.db")
    try:
        with contextlib.redirect_stdout(sys.stderr):  # copy_unlocked prints progress
            db.copy_unlocked(str(plain))
    finally:
        db.close()
        db.engine.dispose()


def smart_playlist_matches(plain: Path) -> tuple[dict[str, set[str]], dict[str, list[str]]]:
    """Track IDs each smart playlist matches now, and the properties it filters on."""
    from pyrekordbox import Rekordbox6Database
    from pyrekordbox.db6.smartlist import SmartList

    matches: dict[str, set[str]] = {}
    props: dict[str, list[str]] = {}
    skipped = 0
    db = Rekordbox6Database(path=plain, unlock=False)
    try:
        for pl in db.get_playlist().all():
            if pl.Attribute != 4 or not pl.SmartList:
                continue
            smart = SmartList()
            smart.parse(pl.SmartList)
            props[str(pl.ID)] = sorted({c.property for c in smart.conditions})
            try:
                matches[str(pl.ID)] = {str(c.ID) for c in db.get_playlist_contents(pl).all()}
            except AttributeError:
                # pyrekordbox 0.4.4 cannot evaluate IN_LAST on its string date columns (survey).
                skipped += 1
    finally:
        db.close()
        db.engine.dispose()
    if skipped:
        log(f"{skipped} smart playlist(s) could not be evaluated (IN_LAST); not used for coverage")
    return matches, props


def load_candidates(conn: sqlite3.Connection) -> list[Candidate]:
    def ids(sql: str) -> set[str]:
        return {str(r[0]) for r in conn.execute(sql)}

    cues = ids("SELECT DISTINCT ContentID FROM djmdCue")
    memory = ids("SELECT DISTINCT ContentID FROM djmdCue WHERE Kind = 0")
    recent = ids("SELECT ContentID FROM djmdCue ORDER BY created_at DESC LIMIT 3")
    hist = ids("SELECT DISTINCT ContentID FROM djmdSongHistory")
    in_pl = ids(
        "SELECT DISTINCT ContentID FROM djmdSongPlaylist "
        f"WHERE PlaylistID NOT IN {SPECIAL_PLAYLIST_IDS}"
    )
    tagged = ids("SELECT DISTINCT ContentID FROM djmdSongMyTag")
    rows = conn.execute(
        """SELECT c.ID, c.FileType, c.Rating, c.KeyID, c.BPM, a.Name, c.Title,
                  COALESCE(c.rb_local_deleted, 0) != 0
           FROM djmdContent c LEFT JOIN djmdArtist a ON a.ID = c.ArtistID
           WHERE COALESCE(c.ServiceID, 0) = 0"""
    )
    out = []
    for tid, ftype, rating, key_id, bpm, artist, title, deleted in rows:
        tid = str(tid)
        dup = normalise(f"{artist or ''} - {title or ''}") if (artist and title) else ""
        out.append(
            Candidate(
                id=tid,
                file_type=int(ftype or 0),
                rating=int(rating or 0),
                key_id=str(key_id or "0"),
                bpm=int(bpm or 0),
                has_cues=tid in cues,
                has_history=tid in hist,
                in_playlist=tid in in_pl,
                my_tagged=tid in tagged,
                dup_key=dup,
                deleted=bool(deleted),
                has_memory_cue=tid in memory,
                has_recent_cue=tid in recent,
            )
        )
    return out


def ancestors(conn: sqlite3.Connection, table: str, ids: set[str]) -> set[str]:
    parent = {str(r[0]): str(r[1]) for r in conn.execute(f'SELECT ID, ParentID FROM "{table}"')}
    out = set(ids)
    for i in ids:
        p = parent.get(i)
        while p and p != "root" and p not in out:
            out.add(p)
            p = parent.get(p)
    return out


def build_sample(plain: Path, target: Path, track_ids: list[str]) -> set[str]:
    """Create target with plain's schema and copy the rows for track_ids. Returns kept playlists."""
    conn = sqlite3.connect(target)
    conn.execute("ATTACH DATABASE ? AS src", (str(plain),))
    ddl = conn.execute(
        "SELECT type, sql FROM src.sqlite_master WHERE sql IS NOT NULL "
        "AND name NOT LIKE 'sqlite_%' ORDER BY type = 'index'"
    ).fetchall()
    for _, sql in ddl:
        conn.execute(sql)

    conn.execute("CREATE TEMP TABLE pick(ID TEXT PRIMARY KEY)")
    conn.executemany("INSERT INTO pick VALUES (?)", [(t,) for t in track_ids])

    def copy(table: str, where: str = "1") -> None:
        conn.execute(f'INSERT INTO main."{table}" SELECT * FROM src."{table}" WHERE {where}')

    for t in FULL_TABLES:
        copy(t)
    copy("djmdContent", "ID IN (SELECT ID FROM pick)")
    for t in CONTENT_CHILD_TABLES:
        copy(t, "ContentID IN (SELECT ID FROM pick)")

    artist_refs = " UNION ".join(f"SELECT {c} FROM main.djmdContent" for c in ARTIST_COLUMNS)
    copy("djmdAlbum", "ID IN (SELECT AlbumID FROM main.djmdContent)")
    copy(
        "djmdArtist",
        f"ID IN ({artist_refs} UNION SELECT AlbumArtistID FROM main.djmdAlbum)",
    )
    copy("djmdGenre", "ID IN (SELECT GenreID FROM main.djmdContent)")
    copy("djmdLabel", "ID IN (SELECT LabelID FROM main.djmdContent)")

    src = sqlite3.connect(f"file:{plain}?mode=ro", uri=True)
    try:
        containing = {
            str(r[0])
            for r in src.execute(
                "SELECT DISTINCT PlaylistID FROM djmdSongPlaylist "
                f"WHERE ContentID IN ({','.join('?' * len(track_ids))})",
                track_ids,
            )
        }
        smart = {str(r[0]) for r in src.execute("SELECT ID FROM djmdPlaylist WHERE Attribute=4")}
        deleted_sql = "SELECT ID FROM djmdPlaylist WHERE rb_local_deleted != 0"
        tombstoned = {str(r[0]) for r in src.execute(deleted_sql)}
        special = {
            str(r[0])
            for r in src.execute(f"SELECT ID FROM djmdPlaylist WHERE ID IN {SPECIAL_PLAYLIST_IDS}")
        }
        keep_pl = ancestors(src, "djmdPlaylist", containing | smart | special | tombstoned)
        hist_ids = {str(r[0]) for r in conn.execute("SELECT HistoryID FROM main.djmdSongHistory")}
        keep_hist = ancestors(src, "djmdHistory", hist_ids)
    finally:
        src.close()

    conn.execute("CREATE TEMP TABLE keep_pl(ID TEXT PRIMARY KEY)")
    conn.executemany("INSERT INTO keep_pl VALUES (?)", [(p,) for p in keep_pl])
    conn.execute("CREATE TEMP TABLE keep_hist(ID TEXT PRIMARY KEY)")
    conn.executemany("INSERT INTO keep_hist VALUES (?)", [(h,) for h in keep_hist])
    copy("djmdPlaylist", "ID IN (SELECT ID FROM keep_pl)")
    copy(
        "djmdSongPlaylist",
        "ContentID IN (SELECT ID FROM pick) AND PlaylistID IN (SELECT ID FROM keep_pl)",
    )
    copy("djmdHistory", "ID IN (SELECT ID FROM keep_hist)")
    # A sampled playlist keeps only some of its entries; number them 1..n in
    # their order, as Rekordbox keeps every playlist (spec §6.4 rule 1).
    conn.execute(
        """UPDATE main.djmdSongPlaylist AS s SET TrackNo = r.n
           FROM (SELECT ID, ROW_NUMBER() OVER (
                     PARTITION BY PlaylistID ORDER BY TrackNo, ID) AS n
                 FROM main.djmdSongPlaylist) AS r
           WHERE s.ID = r.ID"""
    )
    conn.commit()
    conn.execute("DETACH DATABASE src")
    conn.execute("VACUUM")
    conn.close()
    return keep_pl


ANLZ_SUFFIXES = (".DAT", ".EXT")  # beat grid, cues; phrases. Not .2EX (3-band waveforms)


def copy_analysis(plain: Path, source: Path, staged_share: Path, track_ids: list[str]) -> int:
    """Copy the sampled tracks' analysis files from the library's share folder.

    Only files inside `source/share` with an ANLZ suffix are read, by
    copying; nothing in the library is opened. Returns the number copied.
    """
    share = (source / "share").resolve()
    if not share.is_dir():
        return 0
    conn = sqlite3.connect(f"file:{plain}?mode=ro", uri=True)
    try:
        marks = ",".join("?" * len(track_ids))
        rows = conn.execute(
            f"SELECT AnalysisDataPath FROM djmdContent WHERE ID IN ({marks})", track_ids
        ).fetchall()
    finally:
        conn.close()
    copied = 0
    for (analysis,) in rows:
        if not analysis:
            continue
        rel = Path(str(analysis).strip("\\/"))
        folder = (share / rel.parent).resolve()
        if not folder.is_relative_to(share) or folder == share or not folder.is_dir():
            continue
        for f in sorted(folder.iterdir()):
            if f.is_file() and f.suffix.upper() in ANLZ_SUFFIXES:
                dst = staged_share / folder.relative_to(share) / f.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)
                copied += 1
    return copied


def row_counts(conn: sqlite3.Connection) -> dict[str, int]:
    tables = [
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    ]
    return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}


def describe(conn: sqlite3.Connection) -> dict[str, object]:
    """Value shapes that later tasks rely on, without names or paths (spec §12.1)."""

    def id_format(value: str | None) -> str:
        if value is None:
            return "null"
        if re.fullmatch(r"\d+", value):
            return "integer_string"
        if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}", value):
            return "uuid4"
        return "other"

    my_tags = [
        {
            "id": r[0],
            "attribute": r[1],
            "parent": "root" if r[2] == "root" else "id",
            "seq": r[3],
            "has_uuid": bool(r[4]),
        }
        for r in conn.execute(
            "SELECT ID, Attribute, ParentID, Seq, UUID FROM djmdMyTag ORDER BY ID"
        )
    ]
    song_my_tags = [
        {
            "id_format": id_format(r[0]),
            "uuid_format": id_format(r[1]),
            "my_tag_id": r[2],
            "content_id": r[3],
            "track_no": r[4],
            "usn_null": r[5] is None,
            "rb_local_usn": r[6],
        }
        for r in conn.execute(
            "SELECT ID, UUID, MyTagID, ContentID, TrackNo, usn, rb_local_usn "
            "FROM djmdSongMyTag ORDER BY rb_local_usn"
        )
    ]
    return {
        "db_version": conn.execute("SELECT DBVersion FROM djmdProperty").fetchone()[0],
        "local_update_count": conn.execute(
            "SELECT int_1 FROM agentRegistry WHERE registry_id='localUpdateCount'"
        ).fetchone()[0],
        "key_spellings": sorted(r[0] for r in conn.execute("SELECT ScaleName FROM djmdKey")),
        "colours": [
            r[0] for r in conn.execute("SELECT Commnt FROM djmdColor ORDER BY CAST(ID AS INT)")
        ],
        "max_rating": conn.execute("SELECT MAX(Rating) FROM djmdContent").fetchone()[0],
        "bpm_range_x100": list(
            conn.execute("SELECT MIN(BPM), MAX(BPM) FROM djmdContent WHERE BPM > 0").fetchone()
        ),
        "file_types": dict(
            conn.execute("SELECT FileType, COUNT(*) FROM djmdContent GROUP BY FileType")
        ),
        "my_tags": my_tags,
        "song_my_tags": song_my_tags,
    }


def self_check(target: Path, counts: dict[str, int]) -> dict[str, int | None]:
    """Open the fixture as tests will and compare with the manifest (spec §12.1 step 7)."""
    from pyrekordbox import Rekordbox6Database
    from rekordbox_edit.api import search
    from rekordbox_edit.models import SearchRequest

    with tempfile.TemporaryDirectory() as tmp:
        for name in ("master.db", "masterPlaylists6.xml"):
            shutil.copy2(target.parent / name, Path(tmp) / name)
        db = Rekordbox6Database(path=Path(tmp) / "master.db", unlock=False)
        try:
            n_search = len(search(db, SearchRequest()).tracks)
            n_content = db.get_content().count()
            n_playlists = db.get_playlist().count()
            sys.path.insert(0, str(ROOT / "src"))
            from trackchat.library.index import build_index

            n_indexed = len(build_index(db.session).tracks)
            smart: dict[str, int | None] = {}
            for pl in db.get_playlist().all():
                if pl.Attribute == 4:
                    try:
                        smart[str(pl.ID)] = sum(
                            1 for c in db.get_playlist_contents(pl) if not c.rb_local_deleted
                        )
                    except AttributeError:  # pyrekordbox 0.4.4 IN_LAST bug (survey)
                        smart[str(pl.ID)] = None
        finally:
            db.close()
            db.engine.dispose()
    if not (n_search == n_content == counts["djmdContent"]):
        raise SystemExit(f"self-check failed: search={n_search} content={n_content} {counts}")
    if n_playlists != counts["djmdPlaylist"]:
        raise SystemExit("self-check failed: playlist count differs from manifest")
    conn = sqlite3.connect(target)
    try:
        n_dead = conn.execute(
            "SELECT COUNT(*) FROM djmdContent WHERE rb_local_deleted != 0 OR ServiceID != 0"
        ).fetchone()[0]
    finally:
        conn.close()
    if n_indexed != n_content - n_dead:
        raise SystemExit(f"self-check failed: index has {n_indexed}, expected {n_content - n_dead}")
    log(f"self-check ok: {n_content} rows, {n_indexed} live in the index, {n_playlists} playlists")
    return smart


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--source", type=Path, help="folder holding master.db (default: auto)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("-n", type=int, default=50)
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    args = ap.parse_args(argv)

    source = args.source or default_source()
    if source is None or not (source / "master.db").exists():
        log("No Rekordbox library found; skipping the fixture. Integration tests will skip.")
        return 0
    source = source.resolve()
    out: Path = args.out.resolve()
    if out == source:
        raise SystemExit("--out must not be the library folder")
    out.mkdir(parents=True, exist_ok=True)

    from pyrekordbox.utils import get_rekordbox_pid

    if get_rekordbox_pid():
        log("Rekordbox is running; copying anyway (reads only).")

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="rb-fixture-") as tmp_s:
        tmp = Path(tmp_s)
        (tmp / "src").mkdir()
        copy_library(source, tmp / "src")
        plain = tmp / "plain.db"
        log("decrypting a copy…")
        decrypt(tmp / "src", plain)
        matches, smart_props = smart_playlist_matches(plain)

        src = sqlite3.connect(f"file:{plain}?mode=ro", uri=True)
        try:
            cands = load_candidates(src)
        finally:
            src.close()
        choice = choose_tracks(cands, matches, args.n, args.seed)
        n_live = sum(not c.deleted for c in cands)
        log(f"chose {len(choice.ids)} tracks from {n_live} live rows ({len(cands)} in all)")

        staged = tmp / "out"
        staged.mkdir()
        keep_pl = build_sample(plain, staged / "master.db", choice.ids)
        xml_src = tmp / "src" / "masterPlaylists6.xml"
        if xml_src.exists():
            xml = filter_playlist_xml(xml_src.read_text(encoding="utf-8"), keep_pl)
            (staged / "masterPlaylists6.xml").write_text(xml, encoding="utf-8")

        n_anlz = copy_analysis(plain, source, staged / "share", choice.ids)
        log(f"copied {n_anlz} analysis files")

        conn = sqlite3.connect(staged / "master.db")
        try:
            counts = row_counts(conn)
            details = describe(conn)
            shash = schema_hash(conn)
        finally:
            conn.close()

        manifest = {
            "seed": args.seed,
            "n": args.n,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "source_track_rows": len(cands),
            "source_live_tracks": sum(not c.deleted for c in cands),
            "pyrekordbox": version("pyrekordbox"),
            "rekordbox_edit": version("rekordbox-edit"),
            "schema_hash": shash,
            "row_counts": counts,
            "track_ids": sorted(choice.ids),
            "analysis_files": n_anlz,
            "roles": {k: sorted(v) for k, v in sorted(choice.roles.items())},
            "smart_playlists": {
                pid: {"properties": smart_props.get(pid, []), "matches_in_fixture": None}
                for pid in sorted(smart_props)
            },
            **details,
        }
        (staged / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        for name in ("master.db", "masterPlaylists6.xml", "manifest.json"):
            if (staged / name).exists():
                shutil.move(staged / name, out / name)
        if (out / "share").exists():
            shutil.rmtree(out / "share")
        if (staged / "share").exists():
            shutil.move(staged / "share", out / "share")

    smart_counts = self_check(out / "master.db", counts)
    for pid, entry in manifest["smart_playlists"].items():  # type: ignore[union-attr]
        entry["matches_in_fixture"] = smart_counts.get(pid)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    log(f"fixture written to {out} in {time.monotonic() - started:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
