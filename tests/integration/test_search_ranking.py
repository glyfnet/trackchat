"""fuzzy_text and list_values against the fixture (T30: FR-86, FR-87).

Words and values come from the fixture at test time; nothing from the
library is written into this file (FR-72).
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from trackchat.core.textsearch import words
from trackchat.core.track import normalise
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import processes
from trackchat.models.query import TrackQuery
from trackchat.runtime import Runtime
from trackchat.server import build_server
from trackchat.tools.search import resolve_track_ids, search_tracks
from trackchat.tools.values import list_values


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


def _long_title_word(rt: Runtime) -> tuple[str, str]:
    """A track ID and a word of six letters or more found in no other track's
    text, so a page of results can't crowd it out ("Original" is in many)."""
    tracks = rt.library(rt.load_config()).index().tracks
    seen: Counter[str] = Counter()
    for t in tracks:
        seen.update(set(words(f"{t.title} {t.artist} {t.album} {t.comment}")))
    for t in tracks:
        for w in words(t.title):
            if len(w) >= 6 and w.isalpha() and seen[w] == 1:
                return t.id, w
    pytest.skip("fixture has no unique title word of six letters")


def test_typo_finds_the_track(rt: Runtime) -> None:
    tid, word = _long_title_word(rt)
    typo = word[:2] + word[3:]  # drop the third letter
    page = search_tracks(rt, TrackQuery(fuzzy_text=typo, limit=50))
    ids = [t.id for t in page.tracks]
    assert tid in ids
    assert len(page.scores) == len(page.tracks)
    assert page.scores == sorted(page.scores, reverse=True)
    assert all(0 < s <= 1 for s in page.scores)
    assert page.query_echo["fuzzy_text"] == typo


def test_exact_word_scores_at_least_the_typo(rt: Runtime) -> None:
    tid, word = _long_title_word(rt)
    exact = search_tracks(rt, TrackQuery(fuzzy_text=word, limit=50))
    typo = search_tracks(rt, TrackQuery(fuzzy_text=word[:2] + word[3:], limit=50))
    score = dict(zip([t.id for t in exact.tracks], exact.scores, strict=True))[tid]
    typo_score = dict(zip([t.id for t in typo.tracks], typo.scores, strict=True))[tid]
    assert score >= typo_score


def test_plans_refuse_fuzzy_text(rt: Runtime) -> None:
    with pytest.raises(PluginError) as exc:
        resolve_track_ids(rt, None, TrackQuery(fuzzy_text="anything"))
    assert exc.value.code == ErrorCode.INVALID_INPUT and "track_ids" in exc.value.message


def test_text_index_is_built_once_and_fast(rt: Runtime) -> None:
    idx = rt.library(rt.load_config()).index()
    start = time.perf_counter()
    text = idx.text_index()
    assert time.perf_counter() - start < 0.5
    assert len(text) == len(idx.tracks)
    assert idx.text_index() is text


def test_genre_values_match_the_index(rt: Runtime) -> None:
    tracks = rt.library(rt.load_config()).index().tracks
    got = list_values(rt, "genre", limit=200)
    with_genre = sum(1 for t in tracks if t.genre.strip())
    assert sum(v.count for v in got.values) == with_genre
    assert got.total == len(got.values) or got.total > 200
    counts = [v.count for v in got.values]
    assert counts == sorted(counts, reverse=True)


def test_my_tag_values_list_every_tag(rt: Runtime) -> None:
    idx = rt.library(rt.load_config()).index()
    got = list_values(rt, "my_tag", limit=200)
    assert len(got.values) == len({normalise(n) for n in idx.my_tag_names})
    used = Counter(tag for t in idx.tracks for tag in set(t.my_tags))
    assert sum(v.count for v in got.values) == sum(used.values())


def test_contains_scope_and_suggestions(rt: Runtime) -> None:
    all_genres = list_values(rt, "genre", limit=200)
    if not all_genres.values:
        pytest.skip("fixture has no genres")
    top = all_genres.values[0]
    part = top.value[: max(3, len(top.value) // 2)]
    hits = list_values(rt, "genre", contains=part.upper())
    assert top.value in [v.value for v in hits.values] and not hits.suggestions
    scoped = list_values(rt, "genre", scope=TrackQuery(genre=[top.value]))
    assert scoped.values and scoped.values[0].value == top.value
    assert scoped.scope_echo == {"genre": [top.value], "limit": 1}
    word = max(words(top.value), key=len)
    if len(word) >= 5:
        miss = list_values(rt, "genre", contains=word[:2] + word[3:] + "q")
        if not miss.values:
            assert top.value in [v.value for v in miss.suggestions]


def test_list_values_over_mcp(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            ok = await client.call_tool("list_values", {"field": "key", "limit": 5})
            bad = await client.call_tool("list_values", {"field": "key", "limit": 0})
            return tools, ok, bad

    tools, ok, bad = asyncio.run(go())
    ann = tools["list_values"].annotations
    assert ann is not None and ann.read_only_hint is True
    assert not ok.is_error and ok.structured_content["field"] == "key"
    assert bad.is_error and "INVALID_INPUT" in bad.content[0].text
