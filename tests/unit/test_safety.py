"""safety/: plan store, backups, change log, lock (spec §10, §12.2 unit layer)."""

from __future__ import annotations

import json
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from filelock import FileLock

from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.models.plan import Change, ChangeEntry
from claude_rekordbox.safety import backup, changelog, plans
from claude_rekordbox.safety.lock import plugin_lock


def plan(**kw: object) -> plans.StoredPlan:
    args: dict[str, object] = {
        "kind": "track_edit",
        "summary": "s",
        "changes": [Change(label=f"t{i}", field="Genre") for i in range(5)],
        "affected_count": 5,
        "page_size": 2,
        "ttl_minutes": 15,
        "bulk_threshold": 4,
        "writes_enabled": False,
    }
    args.update(kw)
    p = plans.make_plan(**args)  # type: ignore[arg-type]
    return plans.StoredPlan(
        plan=p,
        fingerprint=1,
        engine="prb",
        execute=lambda db: plans.Outcome(0),
        all_changes=list(args["changes"]),  # type: ignore[call-overload]
        created_at=plans.now(),
    )


def test_make_plan_pages_and_flags() -> None:
    p = plan().plan
    assert len(p.changes) == 2 and p.changes_total == 5
    assert p.needs_count_confirmation  # 5 > 4
    assert not plan(affected_count=4).plan.needs_count_confirmation
    assert len(p.token) >= 20


def test_store_get_expire_evict() -> None:
    store = plans.PlanStore(max_plans=2)
    a, b, c = plan(), plan(), plan()
    for s in (a, b, c):
        store.add(s)
    assert len(store) == 2
    with pytest.raises(PluginError) as info:
        store.get(a.plan.token)
    assert info.value.code is ErrorCode.PLAN_NOT_FOUND
    assert store.get(c.plan.token) is c
    c.plan.expires_at = plans.now() - timedelta(seconds=1)
    with pytest.raises(PluginError) as info:
        store.get(c.plan.token)
    assert info.value.code is ErrorCode.PLAN_EXPIRED
    with pytest.raises(PluginError):
        store.get(c.plan.token)  # discarded on expiry


def library(tmp_path: Path, wal: bool = True) -> Path:
    lib = tmp_path / "lib"
    lib.mkdir()
    conn = sqlite3.connect(lib / "master.db")
    conn.execute("CREATE TABLE t(x)")
    conn.commit()
    conn.close()
    (lib / "masterPlaylists6.xml").write_text("<x/>")
    if wal:
        (lib / "master.db-wal").write_bytes(b"wal")
        (lib / "master.db-shm").write_bytes(b"shm")
    return lib


def make_backup(data: Path, lib: Path, reason: str = "track-edit", **kw: object) -> str:
    return backup.create_backup(
        data, lib, reason=reason, summary="s", db_version="6000", local_usn=7, **kw
    )  # type: ignore[arg-type]


def test_backup_create_list_and_meta(tmp_path: Path) -> None:
    data, lib = tmp_path / "data", library(tmp_path)
    share = lib / "share" / "PIONEER" / "USBANLZ" / "a" / "ANLZ0000.DAT"
    share.parent.mkdir(parents=True)
    share.write_bytes(b"anlz")
    bid = make_backup(data, lib, share_files=[str(share)])
    meta = backup.load_meta(data, bid)
    assert set(meta["files"]) == set(backup.LIBRARY_FILES)
    assert meta["had_wal"] == ["master.db-wal", "master.db-shm"]
    assert meta["share_files"] == ["share/PIONEER/USBANLZ/a/ANLZ0000.DAT"]
    (info,) = backup.list_backups(data)
    assert info.backup_id == bid and info.reason == "track-edit" and info.size > 0
    assert backup.latest_backup_time(data) == info.created_at
    assert not list((data / "backups").glob("*.partial"))


def test_restore_replaces_files_and_drops_stale_wal(tmp_path: Path) -> None:
    data, lib = tmp_path / "data", library(tmp_path, wal=False)
    share = lib / "share" / "x.jpg"
    share.parent.mkdir()
    share.write_bytes(b"art")
    bid = make_backup(data, lib, share_files=[str(share)])
    (lib / "masterPlaylists6.xml").write_text("<changed/>")
    (lib / "master.db-wal").write_bytes(b"stale")
    share.unlink()
    backup.restore_files(data, bid, lib)
    assert (lib / "masterPlaylists6.xml").read_text() == "<x/>"
    assert not (lib / "master.db-wal").exists()
    assert share.read_bytes() == b"art"
    assert not list(lib.glob("*.restore-tmp"))


def test_restore_refuses_corrupt_backup(tmp_path: Path) -> None:
    data, lib = tmp_path / "data", library(tmp_path)
    bid = make_backup(data, lib)
    (data / "backups" / bid / "masterPlaylists6.xml").write_text("<tampered/>")
    (lib / "masterPlaylists6.xml").write_text("<live/>")
    with pytest.raises(PluginError) as info:
        backup.restore_files(data, bid, lib)
    assert info.value.code is ErrorCode.WRITE_FAILED
    assert (lib / "masterPlaylists6.xml").read_text() == "<live/>"  # nothing replaced
    assert not list(lib.glob("*.restore-tmp"))


def test_prune_and_discard(tmp_path: Path) -> None:
    data, lib = tmp_path / "data", library(tmp_path)
    ids = [make_backup(data, lib) for _ in range(4)]
    assert backup.prune(data, 2) == ids[:2][::-1]
    assert [b.backup_id for b in backup.list_backups(data)] == ids[2:][::-1]
    backup.discard_backup(data, ids[3])
    assert [b.backup_id for b in backup.list_backups(data)] == [ids[2]]


def test_backup_ids_are_checked(tmp_path: Path) -> None:
    for bad in ("..", "x/../../y", "20260101T000000000000Z-ok"):
        with pytest.raises(PluginError) as info:
            backup.load_meta(tmp_path, bad)
        assert info.value.code is ErrorCode.NOT_FOUND


def test_backup_needs_disk_space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data, lib = tmp_path / "data", library(tmp_path)

    class Usage:
        free = 1

    monkeypatch.setattr(backup.shutil, "disk_usage", lambda p: Usage())
    with pytest.raises(PluginError) as info:
        make_backup(data, lib)
    assert info.value.code is ErrorCode.WRITE_FAILED and "disk space" in info.value.message


def test_changelog(tmp_path: Path) -> None:
    assert changelog.read(tmp_path) == []
    for i in range(3):
        entry = ChangeEntry(
            change_id=f"c{i}",
            at=plans.now(),
            kind="playlist",
            summary=f"s{i}",
            affected_count=i,
            backup_id="b",
        )
        changelog.append(tmp_path, entry, {"changes": [{"title": "Ünïcode"}]})
    with changelog.log_path(tmp_path).open("a", encoding="utf-8") as f:
        f.write("not json\n")
    assert [e.change_id for e in changelog.read(tmp_path)] == ["c2", "c1", "c0"]
    first = json.loads(changelog.log_path(tmp_path).read_text(encoding="utf-8").splitlines()[0])
    assert first["changes"][0]["title"] == "Ünïcode"


def test_plugin_lock_times_out(tmp_path: Path) -> None:
    other = FileLock(str(tmp_path / "write.lock"))
    other.acquire()
    try:
        with pytest.raises(PluginError) as info, plugin_lock(tmp_path, timeout=0.1):
            pass
        assert info.value.code is ErrorCode.LOCKED
    finally:
        other.release()
    with plugin_lock(tmp_path, timeout=0.1):
        pass
