"""BPM compatibility and set ordering (spec §9.2, §9.3, FR-15, FR-34, D-04). Pure.

Tracks without a key or BPM are still ordered (they go last where an order
depends on the missing value) and every transition into or out of them is
reported as a clash.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from claude_rekordbox.core.keys import Key, compatible, key_distance, relation
from claude_rekordbox.core.track import IndexedTrack

Mode = Literal["bpm_ramp", "harmonic"]
Direction = Literal["up", "down", "peak"]
TransitionRelation = Literal["same", "+1", "-1", "relative", "clash", "unknown"]

#: Stand-ins for missing values in harmonic cost: worse than any real value.
MISSING_KEY_DISTANCE = 7
MISSING_BPM_PCT = 50.0


def bpm_change_pct(a: float | None, b: float | None) -> float | None:
    """Percent change from a to b, or None when either is missing."""
    if not a or not b:
        return None
    return (b - a) / a * 100


def bpm_compatible(a: float | None, b: float | None, tol_pct: float, half_double: bool) -> bool:
    """|a-b|/a <= tol, or the same against 2b or b/2 when half_double (spec §9.2)."""
    if not a or not b:
        return False
    targets = [b, b * 2, b / 2] if half_double else [b]
    return any(abs(a - x) / a * 100 <= tol_pct for x in targets)


def _kd(a: Key | None, b: Key | None) -> int:
    return MISSING_KEY_DISTANCE if a is None or b is None else key_distance(a, b)


@dataclass(frozen=True)
class Transition:
    from_id: str
    to_id: str
    key_relation: TransitionRelation
    bpm_change_pct: float | None
    clash: bool


def transition(a: IndexedTrack, b: IndexedTrack, tol_pct: float) -> Transition:
    rel: TransitionRelation = (
        "unknown" if a.key is None or b.key is None else relation(a.key, b.key)
    )
    change = bpm_change_pct(a.bpm, b.bpm)
    key_ok = a.key is not None and b.key is not None and b.key in compatible(a.key)
    bpm_ok = change is not None and abs(change) <= tol_pct
    return Transition(
        from_id=a.id,
        to_id=b.id,
        key_relation=rel,
        bpm_change_pct=None if change is None else round(change, 1),
        clash=not (key_ok and bpm_ok),
    )


def transitions(tracks: Sequence[IndexedTrack], tol_pct: float) -> list[Transition]:
    return [transition(a, b, tol_pct) for a, b in itertools.pairwise(tracks)]


def _ramp(tracks: Sequence[IndexedTrack], descending: bool) -> list[IndexedTrack]:
    """Sort by BPM; tracks with equal BPM are chained by key distance, then ID."""
    known = [t for t in tracks if t.bpm]
    missing = sorted((t for t in tracks if not t.bpm), key=lambda t: t.id)
    groups: dict[float, list[IndexedTrack]] = {}
    for t in known:
        assert t.bpm is not None
        groups.setdefault(t.bpm, []).append(t)
    out: list[IndexedTrack] = []
    for bpm in sorted(groups, reverse=descending):
        left = sorted(groups[bpm], key=lambda t: t.id)
        while left:
            prev = out[-1] if out else None
            pick = min(left, key=lambda t: (_kd(prev.key, t.key) if prev else 0, t.id))
            left.remove(pick)
            out.append(pick)
    return out + missing


def _peak(tracks: Sequence[IndexedTrack], peak_at: float) -> list[IndexedTrack]:
    """Rise to the fastest track at `peak_at` of the way through, then fall."""
    down = _ramp(tracks, descending=True)
    known = [t for t in down if t.bpm]
    missing = down[len(known) :]
    if len(known) < 2:
        return down
    p = round(peak_at * (len(known) - 1))
    right_slots = len(known) - 1 - p
    left: list[IndexedTrack] = []
    right: list[IndexedTrack] = []
    for i, t in enumerate(known[1:]):
        to_left = (i % 2 == 0 and len(left) < p) or len(right) >= right_slots
        (left if to_left else right).append(t)
    return [*reversed(left), known[0], *right, *missing]


def _harmonic(
    tracks: Sequence[IndexedTrack], start: IndexedTrack | None, tol_pct: float
) -> list[IndexedTrack]:
    left = list(tracks)
    if start is None:
        start = min(left, key=lambda t: (t.bpm is None, t.bpm or 0.0, t.id))
    left.remove(start)
    out = [start]
    while left:
        prev = out[-1]

        def cost(t: IndexedTrack, prev: IndexedTrack = prev) -> tuple[float, str]:
            change = bpm_change_pct(prev.bpm, t.bpm)
            pct = MISSING_BPM_PCT if change is None else abs(change)
            return (3 * _kd(prev.key, t.key) + pct, t.id)

        near = [t for t in left if bpm_compatible(prev.bpm, t.bpm, tol_pct, False)]
        pick = min(near or left, key=cost)
        left.remove(pick)
        out.append(pick)
    return out


def order(
    tracks: Sequence[IndexedTrack],
    mode: Mode,
    *,
    tol_pct: float,
    direction: Direction = "up",
    peak_at: float = 0.7,
    start: IndexedTrack | None = None,
) -> list[IndexedTrack]:
    """Deterministic set order (spec §9.3)."""
    if not tracks:
        return []
    if mode == "harmonic":
        return _harmonic(tracks, start, tol_pct)
    if direction == "peak":
        return _peak(tracks, peak_at)
    return _ramp(tracks, descending=direction == "down")
