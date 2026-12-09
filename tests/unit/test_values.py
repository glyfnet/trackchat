"""core/values.py, behind list_values (spec §9.10, FR-87)."""

from __future__ import annotations

from trackchat.core.keys import parse_key
from trackchat.core.track import IndexedTrack
from trackchat.core.values import containing, count_values, ordered, suggestions


def track(tid: str, **kw: object) -> IndexedTrack:
    return IndexedTrack(id=tid, **kw).with_search_fields()  # type: ignore[arg-type]


TRACKS = [
    track("1", genre="Minimal / Deep Tech", my_tags=("Warmup",), key=parse_key("8A")),
    track("2", genre="minimal / deep tech", comment="#warmup peak 2024", release_year=2024),
    track("3", genre="Minimal / Deep Tech", comment="peak peak", format="flac"),
    track("4", genre="Techno", my_tags=("Peak", "Warmup"), colour="Red"),
    track("5", genre="  "),
]


def test_case_variants_merge_under_the_common_spelling() -> None:
    assert count_values(TRACKS, "genre") == {"Minimal / Deep Tech": 3, "Techno": 1}


def test_exact_spelling_keeps_variants_apart() -> None:
    got = count_values(TRACKS, "genre", exact_spelling=True)
    assert got == {"Minimal / Deep Tech": 2, "minimal / deep tech": 1, "Techno": 1}


def test_my_tags_include_unused_names() -> None:
    got = count_values(TRACKS, "my_tag", known=["Warmup", "Peak", "Closing"])
    assert got == {"Warmup": 2, "Peak": 1, "Closing": 0}


def test_comment_words_count_tracks_not_occurrences() -> None:
    got = count_values(TRACKS, "comment_word")
    assert got == {"warmup": 1, "peak": 2}  # "2024" and short words are skipped


def test_single_value_fields() -> None:
    assert count_values(TRACKS, "key") == {"8A": 1}
    assert count_values(TRACKS, "year") == {"2024": 1}
    assert count_values(TRACKS, "colour") == {"Red": 1}
    assert count_values(TRACKS, "format") == {"unknown": 4, "flac": 1}


def test_order_by_count_then_name() -> None:
    counts = {"b": 2, "A": 2, "c": 5}
    assert ordered(counts, "count") == [("c", 5), ("A", 2), ("b", 2)]
    assert ordered(counts, "name") == [("A", 2), ("b", 2), ("c", 5)]


def test_containing_ignores_case_and_accents() -> None:
    counts = count_values(TRACKS, "genre")
    assert containing(counts, "MINIMAL") == {"Minimal / Deep Tech": 3}
    assert containing(counts, "house") == {}


def test_suggestions_for_a_misspelling() -> None:
    counts = count_values(TRACKS, "genre")
    assert [v for v, _ in suggestions(counts, "techo")] == ["Techno", "Minimal / Deep Tech"]
    assert [v for v, _ in suggestions(counts, "minimel")] == ["Minimal / Deep Tech"]
    assert suggestions(counts, "zzzzzz") == []
