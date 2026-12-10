"""core/textsearch.py and fuzzy_text in core/filter.py (spec §9.9, FR-86)."""

from __future__ import annotations

import time

import pytest

from trackchat.core.filter import Resolved, search
from trackchat.core.textsearch import TextIndex, needed_words, words
from trackchat.core.track import IndexedTrack
from trackchat.errors import ErrorCode, PluginError
from trackchat.models.query import SortSpec, TrackQuery


def track(tid: str, **kw: object) -> IndexedTrack:
    return IndexedTrack(id=tid, **kw).with_search_fields()  # type: ignore[arg-type]


TRACKS = [
    track("1", title="Rain Dance", artist="Kerri Chandler", genre="Deep House", bpm=122.0),
    track("2", title="Chandelier", artist="Someone Else", genre="Pop", bpm=100.0),
    track("3", title="Café Del Mar", artist="Energy 52", genre="Trance", label="Ultra"),
    track("4", title="Warehouse", artist="Bo", comment="deep rolling peak time"),
    track("5", title="Dance Floor", artist="Ana", genre="Techno", bpm=130.0),
]
IDX = TextIndex(TRACKS)


def test_words_normalise_and_dedupe() -> None:
    assert words("Café  CAFÉ del-Mar!") == ["cafe", "del", "mar"]


def test_needed_words() -> None:
    assert [needed_words(n) for n in range(1, 7)] == [1, 2, 2, 3, 4, 4]


def test_exact_beats_prefix_beats_inside() -> None:
    sim = IDX.similar("chandler")
    assert sim["chandler"] == 1.0
    assert "chandelier" not in sim or sim["chandelier"] < 1.0
    assert IDX.similar("dan")["dance"] == 0.9  # prefix
    assert IDX.similar("house")["warehouse"] == 0.75  # inside


def test_typo_still_matches() -> None:
    got = IDX.search("kerri chandlr")
    assert set(got) == {"1"}
    assert 0.8 < got["1"] < 1.0


def test_accents_and_case() -> None:
    assert set(IDX.search("CAFE del mar")) == {"3"}
    assert IDX.search("CAFE del mar")["3"] == 1.0


def test_field_weights_rank_title_over_comment() -> None:
    got = IDX.search("deep")
    assert got["1"] > got["4"]  # genre (0.8) beats comment (0.6)


def test_partial_word_coverage() -> None:
    # Three words: two must match.
    assert "5" in IDX.search("dance floor zzzz")
    assert IDX.search("zzzz qqqq") == {}


def test_stop_words_dropped_only_when_others_remain() -> None:
    assert set(IDX.search("the warehouse")) == {"4"}
    assert IDX.search("the") == {}
    assert IDX.search("") == {}


def test_short_words_are_not_fuzzy() -> None:
    assert IDX.search("bx") == {}


def test_filter_ranks_by_score_and_keeps_other_filters() -> None:
    scores = IDX.search("dance")
    q = TrackQuery(fuzzy_text="dance")
    got = [t.id for t in search(TRACKS, q, Resolved(text_scores=scores))]
    assert got[0] in {"1", "5"} and set(got) == set(scores)
    q = TrackQuery(fuzzy_text="dance", bpm_min=125)
    assert [t.id for t in search(TRACKS, q, Resolved(text_scores=scores))] == ["5"]


def test_explicit_sort_wins_over_score() -> None:
    scores = IDX.search("dance")
    q = TrackQuery(fuzzy_text="dance", sort=[SortSpec(key="bpm", order="desc")])
    assert [t.id for t in search(TRACKS, q, Resolved(text_scores=scores))] == ["5", "1"]


def test_unresolved_fuzzy_text_is_an_internal_error() -> None:
    with pytest.raises(PluginError) as exc:
        search(TRACKS, TrackQuery(fuzzy_text="x"))
    assert exc.value.code == ErrorCode.INTERNAL


def test_empty_index() -> None:
    assert len(TextIndex([])) == 0 and TextIndex([]).search("anything") == {}


def test_twenty_thousand_tracks_search_fast() -> None:
    """A synthetic 20k-track index (NFR-03): generous limits, so slow CI runners pass."""
    tracks = [
        IndexedTrack(
            id=str(i),
            title=f"Track{i % 997} Mix{i % 13}",
            artist=f"Artist{i % 1500}",
            genre=("Deep House", "Techno", "Minimal / Deep Tech")[i % 3],
            comment=f"word{i % 300} peak",
        ).with_search_fields()
        for i in range(20_000)
    ]
    start = time.perf_counter()
    idx = TextIndex(tracks)
    built = time.perf_counter() - start
    start = time.perf_counter()
    found = idx.search("artst1234 tecno")
    took = time.perf_counter() - start
    assert found and built < 3.0 and took < 0.5
