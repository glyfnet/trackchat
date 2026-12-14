"""plan_track_edit through apply_plan against the fixture (T8: FR-20, FR-21, D-07, D-09)."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from pyrekordbox.db6.registry import RekordboxAgentRegistry

from trackchat.errors import ErrorCode, PluginError
from trackchat.library import processes
from trackchat.models.query import TrackQuery
from trackchat.runtime import Runtime
from trackchat.server import build_server
from trackchat.tools import safety
from trackchat.tools.edit import plan_track_edit


@pytest.fixture
def rt(library_dir: Path, tmp_path: Path, rekordbox_closed: None) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text("writes_enabled = true\nbulk_threshold = 5\n")
    runtime = Runtime(data, db_path=library_dir / "master.db", unlock=False)
    yield runtime
    runtime.close()


@pytest.fixture
def ids(manifest: dict[str, Any]) -> list[str]:
    dead = set(manifest["roles"]["soft_deleted"])
    return [t for t in manifest["track_ids"] if t not in dead]


def column(library_dir: Path, sql: str, *args: object) -> list[Any]:
    conn = sqlite3.connect(library_dir / "master.db")
    try:
        return [r[0] for r in conn.execute(sql, args)]
    finally:
        conn.close()


def genre_of(library_dir: Path, track_id: str) -> str | None:
    rows = column(
        library_dir,
        "SELECT g.Name FROM djmdContent c LEFT JOIN djmdGenre g ON g.ID = c.GenreID WHERE c.ID = ?",
        track_id,
    )
    return rows[0]


def test_set_genre(rt: Runtime, library_dir: Path, ids: list[str]) -> None:
    targets = ids[:2]
    plan = plan_track_edit(rt, "Genre", value="Plugin Test Genre", track_ids=targets)
    assert plan.kind == "track_edit" and plan.affected_count == 2
    assert {c.track_id for c in plan.changes} == set(targets)
    assert all(c.after == "Plugin Test Genre" for c in plan.changes)
    assert genre_of(library_dir, targets[0]) != "Plugin Test Genre"  # preview writes nothing
    assert RekordboxAgentRegistry.__update_sequence__ == []  # D-17
    result = safety.apply_plan(rt, plan.token)
    assert result.applied == 2 and result.backup_id
    assert [genre_of(library_dir, t) for t in targets] == ["Plugin Test Genre"] * 2


def test_match_replace_title(rt: Runtime, library_dir: Path, ids: list[str]) -> None:
    title = column(library_dir, "SELECT Title FROM djmdContent WHERE ID = ?", ids[0])[0]
    assert title
    piece = title[: max(1, len(title) // 2)]
    plan = plan_track_edit(rt, "Title", match=piece, replace="<X>", track_ids=[ids[0]])
    assert plan.changes[0].before == title
    assert plan.changes[0].after == title.replace(piece, "<X>")
    safety.apply_plan(rt, plan.token)
    assert column(library_dir, "SELECT Title FROM djmdContent WHERE ID = ?", ids[0]) == [
        title.replace(piece, "<X>")
    ]


def test_rating_and_no_change(rt: Runtime, library_dir: Path, ids: list[str]) -> None:
    rating = column(library_dir, "SELECT Rating FROM djmdContent WHERE ID = ?", ids[0])[0]
    plan = plan_track_edit(rt, "Rating", value=str(rating), track_ids=[ids[0]])
    assert plan.affected_count == 0 and plan.skipped[0].reason == "no_change"
    new = (int(rating) + 1) % 6
    safety.apply_plan(rt, plan_track_edit(rt, "Rating", value=str(new), track_ids=[ids[0]]).token)
    assert column(library_dir, "SELECT Rating FROM djmdContent WHERE ID = ?", ids[0]) == [new]


def test_query_targets_every_match(rt: Runtime, ids: list[str]) -> None:
    plan = plan_track_edit(rt, "Comment", value="x", query=TrackQuery(track_ids=ids[:7], limit=1))
    assert plan.affected_count + len(plan.skipped) == 7  # limit ignored
    assert plan.needs_count_confirmation  # 7 > bulk_threshold 5
    with pytest.raises(PluginError) as info:
        safety.apply_plan(rt, plan.token)
    assert info.value.code is ErrorCode.CONFIRMATION_REQUIRED
    assert safety.apply_plan(rt, plan.token, confirm_count=plan.affected_count).applied


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"field": "Genre"}, ErrorCode.INVALID_INPUT),
        ({"field": "Genre", "value": "a", "match": "b", "replace": "c"}, ErrorCode.INVALID_INPUT),
        ({"field": "Genre", "match": "b"}, ErrorCode.INVALID_INPUT),
        ({"field": "BPM", "value": "120"}, ErrorCode.INVALID_INPUT),
        ({"field": "Colour", "value": "Mauve"}, ErrorCode.INVALID_INPUT),
        ({"field": "Colour", "match": "R", "replace": "B"}, ErrorCode.INVALID_INPUT),
        ({"field": "Key", "value": "H#"}, ErrorCode.INVALID_INPUT),
        ({"field": "Rating", "value": "7"}, ErrorCode.INVALID_INPUT),
    ],
)
def test_invalid_requests(
    rt: Runtime, ids: list[str], kwargs: dict[str, Any], code: ErrorCode
) -> None:
    with pytest.raises(PluginError) as info:
        plan_track_edit(rt, track_ids=ids[:1], **kwargs)
    assert info.value.code is code


def test_targets_must_exist(rt: Runtime, manifest: dict[str, Any]) -> None:
    with pytest.raises(PluginError) as info:
        plan_track_edit(rt, "Genre", value="x", track_ids=manifest["roles"]["soft_deleted"])
    assert info.value.code is ErrorCode.NOT_FOUND
    with pytest.raises(PluginError) as info:
        plan_track_edit(rt, "Genre", value="x")
    assert info.value.code is ErrorCode.INVALID_INPUT


def test_plan_while_running_apply_refused(
    rt: Runtime, ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(processes, "rekordbox_running", lambda: True)
    plan = plan_track_edit(rt, "Genre", value="x", track_ids=ids[:1])  # planning is fine
    with pytest.raises(PluginError) as info:
        safety.apply_plan(rt, plan.token)
    assert info.value.code is ErrorCode.REKORDBOX_RUNNING


def test_outside_change_makes_plan_stale(rt: Runtime, library_dir: Path, ids: list[str]) -> None:
    plan = plan_track_edit(rt, "Comment", value="mine", track_ids=ids[:1])
    conn = sqlite3.connect(library_dir / "master.db")
    conn.execute("UPDATE djmdContent SET Commnt = 'theirs' WHERE ID = ?", (ids[0],))
    conn.execute("UPDATE agentRegistry SET int_1 = int_1 + 1 WHERE registry_id='localUpdateCount'")
    conn.commit()
    conn.close()
    with pytest.raises(PluginError) as info:
        safety.apply_plan(rt, plan.token)
    assert info.value.code is ErrorCode.PLAN_STALE
    assert column(library_dir, "SELECT Commnt FROM djmdContent WHERE ID = ?", ids[0]) == ["theirs"]


def test_search_sees_the_edit(rt: Runtime, ids: list[str]) -> None:
    from trackchat.tools.search import search_tracks

    safety.apply_plan(rt, plan_track_edit(rt, "Genre", value="Zz Unique", track_ids=ids[:1]).token)
    page = search_tracks(rt, TrackQuery(genre=["zz unique"]))
    assert [t.id for t in page.tracks] == ids[:1]


def test_plan_and_apply_over_mcp(rt: Runtime, ids: list[str]) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            plan = await client.call_tool(
                "plan_track_edit", {"field": "Label", "value": "MCP Label", "track_ids": ids[:1]}
            )
            token = plan.structured_content["token"]
            applied = await client.call_tool("apply_plan", {"token": token})
            tools = {t.name: t for t in (await client.list_tools()).tools}
            return plan, applied, tools

    plan, applied, tools = asyncio.run(go())
    assert not plan.is_error and not applied.is_error
    assert applied.structured_content["applied"] == 1
    assert tools["plan_track_edit"].annotations.read_only_hint is True
    assert tools["apply_plan"].annotations.destructive_hint is True
    writers = {n for n, t in tools.items() if not t.annotations.read_only_hint}
    # apply_plan is the only tool that writes the library; two change only
    # writes_enabled in config.toml (D-28), and two add files outside it (D-31).
    # save_cue_settings changes only config.toml's [cues] table (D-41).
    assert writers == {
        "apply_plan",
        "enable_writes",
        "disable_writes",
        "save_cue_settings",
        "extract_zip",
        "add_to_apple_music",
    }
    destructive = {n for n, t in tools.items() if t.annotations.destructive_hint}
    assert destructive == {"apply_plan"}
