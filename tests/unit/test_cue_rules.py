"""core/cues.py and duplicates.audio_groups (FR-95, FR-96)."""

from __future__ import annotations

from trackchat.core import cues
from trackchat.core.cues import Cue
from trackchat.core.duplicates import Group, audio_groups
from trackchat.core.track import IndexedTrack


def cue(id: str, kind: int, at: int, out: int = -1, track: str = "t") -> Cue:
    return Cue(id=id, track_id=track, kind=kind, in_ms=at, out_ms=out)


def removed(found: dict[str, list[cues.Duplicate]]) -> dict[str, list[tuple[str, str]]]:
    return {t: [(d.remove.id, d.keep.id) for d in ds] for t, ds in found.items()}


def test_hot_cues_at_the_same_spot_keep_the_lowest_slot() -> None:
    found = cues.find_duplicates([cue("b", 2, 1000), cue("a", 1, 1005), cue("d", 5, 1000)])
    assert removed(found) == {"t": [("b", "a"), ("d", "a")]}


def test_tolerance_and_types() -> None:
    assert cues.find_duplicates([cue("a", 1, 1000), cue("b", 2, 1011)]) == {}
    assert removed(cues.find_duplicates([cue("a", 1, 1000), cue("b", 2, 1011)], 20)) == {
        "t": [("b", "a")]
    }
    memory_on_hot = [cue("h", 1, 1000), cue("m", 0, 1000)]
    assert cues.find_duplicates(memory_on_hot) == {}
    assert removed(cues.find_duplicates(memory_on_hot, include_memory_at_hot_cues=True)) == {
        "t": [("m", "h")]
    }
    two_memory = [cue("m2", 0, 2000), cue("m1", 0, 2000)]
    assert removed(cues.find_duplicates(two_memory)) == {"t": [("m2", "m1")]}


def test_loops_must_have_the_same_length() -> None:
    point_and_loop = [cue("a", 1, 1000), cue("b", 2, 1000, out=5000)]
    assert cues.find_duplicates(point_and_loop) == {}
    loops = [cue("a", 1, 1000, out=5000), cue("b", 2, 1000, out=5004), cue("c", 3, 1000, out=9000)]
    assert removed(cues.find_duplicates(loops)) == {"t": [("b", "a")]}


def test_tracks_are_separate_and_labels() -> None:
    found = cues.find_duplicates([cue("a", 1, 0, track="x"), cue("b", 1, 0, track="y")])
    assert found == {}
    assert cue("a", 9, 0).label == "hot cue H" and cue("m", 0, 0).label == "memory cue"
    assert cues.position(83_456) == "1:23.456" and cues.position(-5) == "0:00.000"


def track(id: str, **kw: object) -> IndexedTrack:
    base: dict[str, object] = {"artist": f"A{id}", "title": f"T{id}", "length_s": 300}
    base.update(kw)
    return IndexedTrack(id=id, **base)  # type: ignore[arg-type]


def test_audio_groups() -> None:
    a, b, c, d = track("1"), track("2"), track("3"), track("4", length_s=301)
    sizes = {"1": 1000, "2": 1000, "3": 1000, "4": 1000}
    (g,) = audio_groups([a, b, d], sizes, [])
    assert g.reason == "same_audio" and [t.id for t in g.tracks] == ["1", "2"]
    known = [Group("x", "same_name", (a, b, c))]
    assert audio_groups([a, b], sizes, known) == []
    assert audio_groups([a, b], {"1": 0, "2": 0}, []) == []
