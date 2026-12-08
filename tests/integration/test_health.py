"""check_library and get_library_stats against the fixture (T14: FR-16, FR-40 to FR-42)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from claude_rekordbox.library import processes
from claude_rekordbox.library.index import LibraryIndex
from claude_rekordbox.models.query import TrackQuery
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.server import build_server
from claude_rekordbox.tools import health
from claude_rekordbox.tools.health import check_library, get_library_stats


@pytest.fixture(autouse=True)
def no_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processes, "rekordbox_running", lambda: False)
    monkeypatch.setattr(processes, "agent_running", lambda: False)


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path) -> Iterator[Runtime]:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "config.toml").write_text("page_size = 200\n")
    runtime = Runtime(tmp_path / "data", db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


@pytest.fixture
def idx(rt: Runtime) -> LibraryIndex:
    return rt.library(rt.load_config()).index()


def test_missing_files(rt: Runtime, idx: LibraryIndex, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whether the maintainer's files exist here varies, so the disk check is faked."""
    present = {t.path for t in idx.tracks[::2] if t.path}
    monkeypatch.setattr(health, "_missing", lambda t: t.path not in present)
    got = check_library(rt, ["missing_files"])
    expected = {t.id for t in idx.tracks if t.path not in present}
    assert got.totals == {"missing_files": len(expected)}
    assert {m.track.id for m in got.missing_files} == expected
    assert got.duplicates == [] and got.untagged == []


def test_duplicates_cover_the_fixture_pair(
    rt: Runtime, idx: LibraryIndex, manifest: dict[str, Any]
) -> None:
    got = check_library(rt, ["duplicates"])
    assert got.totals["duplicates"] == len(got.duplicates)
    grouped = [{c.id for c in g.copies} for g in got.duplicates]
    assert all(len(g) >= 2 for g in grouped)
    live = set(idx.by_id)
    pair = [t for t in manifest["roles"].get("duplicate_pair", []) if t in live]
    if len(pair) >= 2:
        assert any(set(pair) <= g for g in grouped)
    for g in got.duplicates:
        assert g.reason in {"same_name", "same_file"}
        assert all(c.playlist_count >= 0 for c in g.copies)


def test_untagged_matches_roles(rt: Runtime, idx: LibraryIndex, manifest: dict[str, Any]) -> None:
    got = check_library(rt, ["untagged"])
    by_id = {u.track.id: set(u.missing) for u in got.untagged}
    assert got.totals["untagged"] == len(by_id)
    for tid in manifest["roles"].get("bpm_zero", []):
        if tid in idx.by_id:
            assert "no_bpm" in by_id[tid]
    for tid in manifest["roles"].get("no_key", []):
        if tid in idx.by_id:
            assert "no_key" in by_id[tid]
    assert sum(got.untagged_by_reason.values()) == sum(len(r) for r in by_id.values())


def test_paging_and_scope(rt: Runtime, idx: LibraryIndex) -> None:
    full = check_library(rt, ["untagged"])
    if full.totals["untagged"] < 3:
        pytest.skip("too few untagged tracks")
    first = check_library(rt, ["untagged"], limit=2)
    second = check_library(rt, ["untagged"], offset=2, limit=2)
    assert [u.track.id for u in first.untagged + second.untagged] == [
        u.track.id for u in full.untagged[:4]
    ]
    some = [t.id for t in idx.tracks[:5]]
    scoped = check_library(rt, ["untagged"], scope=TrackQuery(track_ids=some))
    assert scoped.checked_tracks == 5
    assert {u.track.id for u in scoped.untagged} <= set(some)


def test_stats(rt: Runtime, idx: LibraryIndex) -> None:
    s = get_library_stats(rt)
    assert s.total == len(idx.tracks)
    for buckets in (s.by_genre, s.by_key, s.by_bpm, s.by_format, s.by_rating):
        assert sum(b.count for b in buckets) == s.total
    assert s.never_played == sum(t.play_count == 0 for t in idx.tracks)
    assert s.total_length_s == sum(t.length_s for t in idx.tracks)
    lows = [int(b.value.split("-")[0]) for b in s.by_bpm if b.value != "none"]
    assert lows == sorted(lows)
    genre = next(b.value for b in s.by_genre if b.value != "(none)")
    scoped = get_library_stats(rt, TrackQuery(genre=[genre]))
    assert 0 < scoped.total <= s.total and scoped.scope_echo == {"genre": [genre]}


def test_over_mcp(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            a = await client.call_tool("check_library", {"checks": ["duplicates"], "limit": 1})
            b = await client.call_tool("get_library_stats", {})
            return a, b

    a, b = asyncio.run(go())
    assert not a.is_error and len(a.structured_content["duplicates"]) <= 1
    assert not b.is_error and b.structured_content["total"] > 0
