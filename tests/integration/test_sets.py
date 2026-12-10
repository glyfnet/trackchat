"""find_compatible_tracks and order_tracks against the fixture (T10: FR-15, FR-34)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from trackchat.core.keys import compatible, parse_key
from trackchat.core.ordering import bpm_compatible
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import processes
from trackchat.library.index import LibraryIndex
from trackchat.models.query import TrackQuery
from trackchat.runtime import Runtime
from trackchat.server import build_server
from trackchat.tools.sets import find_compatible_tracks, order_tracks


@pytest.fixture(autouse=True)
def no_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processes, "rekordbox_running", lambda: False)
    monkeypatch.setattr(processes, "agent_running", lambda: False)


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path) -> Iterator[Runtime]:
    (tmp_path / "data").mkdir()
    runtime = Runtime(tmp_path / "data", db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


@pytest.fixture
def idx(rt: Runtime) -> LibraryIndex:
    return rt.library(rt.load_config()).index()


def seed_with_matches(idx: LibraryIndex, half_double: bool = False) -> str:
    """The track with the most compatible partners, so tests have something to check."""
    best, most = None, 0
    for s in idx.tracks:
        if not (s.bpm and s.key):
            continue
        n = sum(
            1
            for t in idx.tracks
            if t.id != s.id
            and t.key in compatible(s.key)
            and bpm_compatible(s.bpm, t.bpm, 6, half_double)
        )
        if n > most:
            best, most = s.id, n
    if best is None:
        pytest.skip("no track in the fixture has a compatible partner")
    return best


def test_compatible_matches_rules(rt: Runtime, idx: LibraryIndex) -> None:
    sid = seed_with_matches(idx)
    seed = idx.by_id[sid]
    assert seed.key and seed.bpm
    page = find_compatible_tracks(rt, sid, extra=TrackQuery(limit=200))
    assert page.total >= len(page.tracks) >= 1
    assert page.seed.id == sid and sid not in {t.id for t in page.tracks}
    assert set(page.keys) == {k.camelot for k in compatible(seed.key)}
    tracks = list(page.tracks)  # pages are capped (NFR-04): collect them all
    while len(tracks) < page.total:
        more = find_compatible_tracks(rt, sid, extra=TrackQuery(limit=200, offset=len(tracks)))
        assert more.tracks
        tracks += more.tracks
    expected = {
        t.id
        for t in idx.tracks
        if t.id != sid
        and t.key in compatible(seed.key)
        and bpm_compatible(seed.bpm, t.bpm, 6, False)
    }
    assert {t.id for t in tracks} == expected
    for t in tracks:
        assert parse_key(t.key) in compatible(seed.key)
        assert abs(t.bpm_change_pct) <= 6.05
        assert t.key_relation in {"same", "+1", "-1", "relative"}
    # Closest first: every "same" key before any other relation.
    rels = [t.key_relation == "same" for t in tracks]
    assert rels == sorted(rels, reverse=True)


def test_compatible_half_double_is_superset(rt: Runtime, idx: LibraryIndex) -> None:
    sid = seed_with_matches(idx)
    plain = find_compatible_tracks(rt, sid, extra=TrackQuery(limit=200))
    wide = find_compatible_tracks(rt, sid, include_half_double=True, extra=TrackQuery(limit=200))
    assert {t.id for t in plain.tracks} <= {t.id for t in wide.tracks}


def test_compatible_tolerance_and_extra(rt: Runtime, idx: LibraryIndex) -> None:
    sid = seed_with_matches(idx)
    tight = find_compatible_tracks(rt, sid, bpm_tolerance_pct=0.5, extra=TrackQuery(limit=200))
    loose = find_compatible_tracks(rt, sid, bpm_tolerance_pct=20, extra=TrackQuery(limit=200))
    assert tight.total <= loose.total
    first = loose.tracks[0].id
    narrowed = find_compatible_tracks(
        rt, sid, bpm_tolerance_pct=20, extra=TrackQuery(exclude_track_ids=[first], limit=200)
    )
    assert narrowed.total == loose.total - 1
    with pytest.raises(PluginError) as e:
        find_compatible_tracks(rt, sid, extra=TrackQuery(bpm_min=100))
    assert e.value.code == ErrorCode.INVALID_INPUT


def test_compatible_errors(rt: Runtime, idx: LibraryIndex) -> None:
    with pytest.raises(PluginError) as e:
        find_compatible_tracks(rt, "0")
    assert e.value.code == ErrorCode.NOT_FOUND
    no_bpm = next((t.id for t in idx.tracks if not t.bpm), None)
    if no_bpm:
        with pytest.raises(PluginError) as e:
            find_compatible_tracks(rt, no_bpm)
        assert e.value.code == ErrorCode.INVALID_INPUT


@pytest.mark.parametrize(
    ("mode", "direction"),
    [("harmonic", "up"), ("bpm_ramp", "up"), ("bpm_ramp", "down"), ("bpm_ramp", "peak")],
)
def test_order_is_a_permutation(rt: Runtime, idx: LibraryIndex, mode: Any, direction: Any) -> None:
    ids = [t.id for t in idx.tracks][:30]
    out = order_tracks(rt, track_ids=ids, mode=mode, direction=direction)
    assert sorted(t.id for t in out.ordered) == sorted(ids)
    assert len(out.transitions) == len(ids) - 1
    assert out.clash_count == sum(s.clash for s in out.transitions)
    assert [s.from_id for s in out.transitions] == [t.id for t in out.ordered[:-1]]
    assert out.total_length_s == sum(idx.by_id[t].length_s for t in ids)
    if mode == "bpm_ramp" and direction == "up":
        bpms = [t.bpm for t in out.ordered if t.bpm]
        assert bpms == sorted(bpms)


def test_order_playlist_and_start(rt: Runtime, idx: LibraryIndex) -> None:
    pid = max(
        (p for p, pl in idx.playlists.items() if pl.kind == "playlist"),
        key=lambda p: len(set(idx.playlist_tracks.get(p, []))),
    )
    members = list(dict.fromkeys(idx.playlist_tracks[pid]))
    if len(members) < 2:
        pytest.skip("no playlist with 2+ tracks")
    out = order_tracks(rt, playlist=idx.paths[pid], start_track_id=members[-1])
    assert out.ordered[0].id == members[-1]
    assert sorted(t.id for t in out.ordered) == sorted(members)


def test_order_errors(rt: Runtime, idx: LibraryIndex) -> None:
    ids = [t.id for t in idx.tracks][:3]
    cases: list[dict[str, Any]] = [
        {},
        {"track_ids": ids, "playlist": "x"},
        {"track_ids": ids, "peak_at": 2},
        {"track_ids": ids, "start_track_id": "0"},
    ]
    for kwargs in cases:
        with pytest.raises(PluginError) as e:
            order_tracks(rt, **kwargs)
        assert e.value.code == ErrorCode.INVALID_INPUT
    with pytest.raises(PluginError) as e:
        order_tracks(rt, track_ids=["0"])
    assert e.value.code == ErrorCode.NOT_FOUND


def test_over_mcp(rt: Runtime, idx: LibraryIndex) -> None:
    sid = seed_with_matches(idx)
    ids = [t.id for t in idx.tracks][:5]

    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            a = await client.call_tool("find_compatible_tracks", {"track_id": sid})
            b = await client.call_tool("order_tracks", {"track_ids": ids, "mode": "bpm_ramp"})
            return a, b

    a, b = asyncio.run(go())
    assert not a.is_error and a.structured_content["seed"]["id"] == sid
    assert not b.is_error and len(b.structured_content["ordered"]) == 5
