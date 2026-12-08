"""core/ordering.py: BPM compatibility and set ordering (spec §9.2, §9.3, FR-34)."""

from __future__ import annotations

import random

import pytest

from claude_rekordbox.core.keys import parse_key
from claude_rekordbox.core.ordering import (
    bpm_change_pct,
    bpm_compatible,
    order,
    transition,
    transitions,
)
from claude_rekordbox.core.track import IndexedTrack


def t(tid: str, bpm: float | None, key: str | None = None) -> IndexedTrack:
    return IndexedTrack(id=tid, bpm=bpm, key=parse_key(key))


def ids(tracks: list[IndexedTrack]) -> list[str]:
    return [x.id for x in tracks]


@pytest.mark.parametrize(
    ("a", "b", "half_double", "ok"),
    [
        (120, 126, False, True),  # 5%
        (120, 128, False, False),  # 6.7%
        (120, 113, False, True),
        (128, 64, False, False),
        (128, 64, True, True),
        (64, 128, True, True),
        (128, 66, True, True),
        (None, 120, True, False),
        (120, None, False, False),
    ],
)
def test_bpm_compatible(a: float | None, b: float | None, half_double: bool, ok: bool) -> None:
    assert bpm_compatible(a, b, 6, half_double) is ok


def test_bpm_change_pct() -> None:
    assert bpm_change_pct(100, 110) == pytest.approx(10)
    assert bpm_change_pct(None, 110) is None


def test_transition_relations() -> None:
    a = t("a", 124, "8A")
    assert transition(a, t("b", 125, "8A"), 6).key_relation == "same"
    assert transition(a, t("b", 125, "9A"), 6).key_relation == "+1"
    assert transition(a, t("b", 125, "8B"), 6).key_relation == "relative"
    clash = transition(a, t("b", 125, "3B"), 6)
    assert clash.key_relation == "clash" and clash.clash
    fast = transition(a, t("b", 140, "8A"), 6)
    assert fast.key_relation == "same" and fast.clash and fast.bpm_change_pct == 12.9
    unknown = transition(a, t("b", 125, None), 6)
    assert unknown.key_relation == "unknown" and unknown.clash
    assert transition(a, t("b", None, "8A"), 6).clash


def test_ramp_up_down_missing_last() -> None:
    tracks = [t("1", 128), t("2", None), t("3", 120), t("4", 124)]
    assert ids(order(tracks, "bpm_ramp", tol_pct=6)) == ["3", "4", "1", "2"]
    assert ids(order(tracks, "bpm_ramp", tol_pct=6, direction="down")) == ["1", "4", "3", "2"]


def test_ramp_ties_by_key_distance_then_id() -> None:
    tracks = [t("1", 120, "8A"), t("2", 124, "3A"), t("3", 124, "9A"), t("4", 124, "8A")]
    # After 8A at 120: the 124s chain 8A (same), then 9A, then 3A.
    assert ids(order(tracks, "bpm_ramp", tol_pct=6)) == ["1", "4", "3", "2"]


def test_peak_rises_then_falls() -> None:
    tracks = [t(str(i), 110 + i) for i in range(10)]
    out = order(tracks, "bpm_ramp", tol_pct=6, direction="peak", peak_at=0.7)
    bpms = [x.bpm for x in out]
    top = bpms.index(max(b for b in bpms if b is not None))
    assert top == round(0.7 * 9)
    assert bpms[: top + 1] == sorted(bpms[: top + 1])  # type: ignore[type-var]
    assert bpms[top:] == sorted(bpms[top:], reverse=True)  # type: ignore[type-var]
    assert sorted(ids(out)) == sorted(ids(tracks))


@pytest.mark.parametrize("peak_at", [0.0, 1.0])
def test_peak_at_the_ends(peak_at: float) -> None:
    tracks = [t(str(i), 110 + i) for i in range(5)]
    out = order(tracks, "bpm_ramp", tol_pct=6, direction="peak", peak_at=peak_at)
    expected = ["4", "3", "2", "1", "0"] if peak_at == 0 else ["0", "1", "2", "3", "4"]
    assert ids(out) == expected


def test_harmonic_chains_keys() -> None:
    tracks = [
        t("a", 120, "8A"),
        t("b", 122, "3B"),
        t("c", 121, "9A"),
        t("d", 123, "10A"),
        t("e", 122, "4B"),
    ]
    out = order(tracks, "harmonic", tol_pct=6)
    # Slowest first; then the lowest 3*key_distance + |dBPM%| each step.
    assert ids(out) == ["a", "c", "d", "b", "e"]
    assert [s.key_relation for s in transitions(out, 6)] == ["+1", "+1", "clash", "+1"]


def test_harmonic_start_and_determinism() -> None:
    rng = random.Random(7)
    keys = [f"{n}{c}" for n in range(1, 13) for c in "AB"]
    tracks = [t(str(i), rng.uniform(118, 130), rng.choice(keys)) for i in range(40)]
    first = order(tracks, "harmonic", tol_pct=6, start=tracks[5])
    assert first[0] is tracks[5]
    shuffled = tracks[:]
    rng.shuffle(shuffled)
    assert ids(order(shuffled, "harmonic", tol_pct=6, start=tracks[5])) == ids(first)
    assert sorted(ids(first)) == sorted(ids(tracks))


def test_harmonic_prefers_within_tolerance() -> None:
    # c has the same key but is 20% faster; b clashes on key but is in range.
    tracks = [t("a", 120, "8A"), t("b", 122, "2B"), t("c", 144, "8A")]
    assert ids(order(tracks, "harmonic", tol_pct=6)) == ["a", "b", "c"]


def test_empty_and_single() -> None:
    assert order([], "harmonic", tol_pct=6) == []
    one = [t("x", None)]
    assert ids(order(one, "bpm_ramp", tol_pct=6, direction="peak")) == ["x"]
    assert ids(order(one, "harmonic", tol_pct=6)) == ["x"]
