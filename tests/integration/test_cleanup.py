"""Duplicate cues and merging duplicates against the fixture (T35: FR-95 to FR-97)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from trackchat.errors import PluginError
from trackchat.library.index import LibraryIndex
from trackchat.library.reads import history_entries, song_tags
from trackchat.runtime import Runtime
from trackchat.tools import safety
from trackchat.tools.cleanup import plan_merge_duplicates, plan_remove_duplicate_cues
from trackchat.tools.health import check_library
from trackchat.tools.my_tags import plan_my_tags


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path, rekordbox_closed: None) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text("writes_enabled = true\nbulk_threshold = 1000\n")
    runtime = Runtime(data, db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


def sql(library_dir: Path, query: str, *args: object) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        rows = conn.execute(query, args).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


def index(rt: Runtime) -> LibraryIndex:
    return rt.library(rt.load_config()).index()


def add_duplicate_cue(library_dir: Path) -> tuple[str, str]:
    """Copy a live track's hot cue A into slot B at the same spot, in both tables."""
    (cid, cue_id, cues) = sql(
        library_dir,
        "SELECT q.ContentID, q.ID, cc.Cues FROM djmdCue q "
        "JOIN contentCue cc ON cc.ContentID = q.ContentID "
        "JOIN djmdContent c ON c.ID = q.ContentID "
        "WHERE q.Kind = 1 AND c.rb_local_deleted = 0 AND cc.rb_cue_count = 1 LIMIT 1",
    )[0]
    cols = [r[1] for r in sql(library_dir, "PRAGMA table_info(djmdCue)")]
    new_id = "999000111"
    select = ", ".join(
        "?" if c == "ID" else ("2" if c == "Kind" else ("'dup-uuid'" if c == "UUID" else c))
        for c in cols
    )
    sql(
        library_dir,
        f"INSERT INTO djmdCue ({', '.join(cols)}) SELECT {select} FROM djmdCue WHERE ID = ?",
        new_id,
        cue_id,
    )
    entries = json.loads(cues)
    entries.append({**entries[0], "ID": new_id, "Kind": 2, "UUID": "dup-uuid"})
    sql(
        library_dir,
        "UPDATE contentCue SET Cues = ?, rb_cue_count = 2 WHERE ContentID = ?",
        json.dumps(entries, separators=(",", ":")),
        cid,
    )
    return str(cid), new_id


def test_find_and_remove_duplicate_cues(rt: Runtime, library_dir: Path) -> None:
    before = check_library(rt, checks=["duplicate_cues"])
    tid, new_id = add_duplicate_cue(library_dir)
    r = check_library(rt, checks=["duplicate_cues"])
    assert r.duplicate_cue_count == before.duplicate_cue_count + 1
    found = next(d for d in r.duplicate_cues if d.track.id == tid)
    assert [(c.cue_id, c.label, c.same_as) for c in found.remove] == [
        (new_id, "hot cue B", "hot cue A")
    ]

    p = plan_remove_duplicate_cues(rt, track_ids=[tid])
    assert p.kind == "cues" and p.affected_count == 1
    assert p.changes[0].before[0].startswith("hot cue B at ")
    safety.apply_plan(rt, p.token)

    assert sql(library_dir, "SELECT COUNT(*) FROM djmdCue WHERE ID = ?", new_id) == [(0,)]
    (cues, n) = sql(
        library_dir, "SELECT Cues, rb_cue_count FROM contentCue WHERE ContentID = ?", tid
    )[0]
    assert n == 1 and [e["ID"] for e in json.loads(cues)] != [new_id] and len(json.loads(cues)) == 1
    again = plan_remove_duplicate_cues(rt, track_ids=[tid])
    assert again.affected_count == 0 and "No duplicate cues found." in again.warnings
    with pytest.raises(PluginError):
        check_library(rt, checks=["duplicate_cues"], cue_tolerance_ms=-1)


def test_merge_moves_playlists_tags_and_history(rt: Runtime, library_dir: Path) -> None:
    idx = index(rt)
    in_playlist = {
        t
        for p, ids in idx.playlist_tracks.items()
        if idx.playlists[p].kind == "playlist"
        for t in ids
    }
    with_history = {
        str(r[0])
        for r in sql(
            library_dir, "SELECT ContentID FROM djmdSongHistory WHERE rb_local_deleted = 0"
        )
    }
    copy = next((t for t in idx.by_id if t in in_playlist and t in with_history), None) or next(
        t for t in idx.by_id if t in in_playlist
    )
    keep = next(t for t in idx.by_id if t != copy and t not in in_playlist)
    tag = sorted(idx.my_tag_names)[0] if idx.my_tag_names else None
    if tag:
        safety.apply_plan(rt, plan_my_tags(rt, add=[tag], track_ids=[copy]).token)
    idx = index(rt)
    db = rt.library(rt.load_config()).db()
    copy_lists = [p for p in idx.by_id[copy].playlist_ids if idx.playlists[p].kind == "playlist"]
    positions = {p: idx.playlist_tracks[p].index(copy) for p in copy_lists}
    history = history_entries(db, [keep, copy])
    tags = song_tags(db, [keep, copy])
    plays = idx.by_id[keep].play_count + idx.by_id[copy].play_count
    rating = max(idx.by_id[keep].rating, idx.by_id[copy].rating)

    p = plan_merge_duplicates(rt, keep, [copy])
    assert p.kind == "merge" and p.affected_count == 2
    assert {c.field for c in p.changes} >= {"playlists", "collection"}
    safety.apply_plan(rt, p.token)

    idx = index(rt)
    db = rt.library(rt.load_config()).db()
    assert copy not in idx.by_id
    for pid, pos in positions.items():
        assert idx.playlist_tracks[pid][pos] == keep
    assert history_entries(db, [keep]) == history
    assert song_tags(db, [keep]).get(keep, set()) == tags.get(keep, set()) | tags.get(copy, set())
    assert idx.by_id[keep].play_count == plays and idx.by_id[keep].rating == rating


def test_merge_refuses_bad_input(rt: Runtime) -> None:
    ids = list(index(rt).by_id)
    for keep, copies in ((ids[0], []), (ids[0], [ids[0]]), (ids[0], ["nope"]), (ids[0], ids[1:23])):
        with pytest.raises(PluginError):
            plan_merge_duplicates(rt, keep, copies)
