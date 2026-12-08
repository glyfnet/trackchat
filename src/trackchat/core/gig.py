"""Gig readiness: will every track in a set play, and play well? (FR-80). Pure.

Player facts are a conservative summary of Pioneer DJ's published specs and
are not verified on hardware (spec §9.5): players before the CDJ-2000NXS2
and XDJ-1000MK2 ("older players") can't play FLAC or ALAC, and read up to
48 kHz. Any player can't play a file that isn't there.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from trackchat.core.duplicates import duplicate_key
from trackchat.core.track import IndexedTrack

Problem = Literal[
    "missing_file",
    "unsupported_format",
    "sample_rate_too_high",
    "low_bitrate",
    "not_analysed",
    "no_cues",
    "no_key",
    "no_bpm",
    "repeated",
    "duplicate",
]
#: Problems that stop a track playing at all; everything else is a warning.
BLOCKING: frozenset[Problem] = frozenset(
    {"missing_file", "unsupported_format", "sample_rate_too_high"}
)
PROBLEM_ORDER: tuple[Problem, ...] = (
    "missing_file",
    "unsupported_format",
    "sample_rate_too_high",
    "low_bitrate",
    "not_analysed",
    "no_cues",
    "no_key",
    "no_bpm",
    "repeated",
    "duplicate",
)
LOSSY = frozenset({"mp3", "mp4", "m4a"})
#: Above this an m4a file is ALAC, not AAC (AAC tops out at 320 kbps in practice).
ALAC_MIN_KBPS = 400
OLDER_MAX_SAMPLE_RATE = 48000


@dataclass(frozen=True)
class Options:
    older_players: bool = False
    min_bitrate: int = 320


def is_alac(t: IndexedTrack) -> bool:
    return t.format == "m4a" and (t.bitrate or 0) >= ALAC_MIN_KBPS


def track_problems(t: IndexedTrack, *, exists: bool, cues: int, opts: Options) -> list[Problem]:
    out: list[Problem] = []
    if not exists:
        out.append("missing_file")
    if t.format == "unknown" or (opts.older_players and (t.format == "flac" or is_alac(t))):
        out.append("unsupported_format")
    if opts.older_players and (t.sample_rate or 0) > OLDER_MAX_SAMPLE_RATE:
        out.append("sample_rate_too_high")
    if t.format in LOSSY and not is_alac(t) and t.bitrate and t.bitrate < opts.min_bitrate:
        out.append("low_bitrate")
    if not t.analysed:
        out.append("not_analysed")
    if cues == 0:
        out.append("no_cues")
    if t.key is None:
        out.append("no_key")
    if not t.bpm:
        out.append("no_bpm")
    return out


@dataclass(frozen=True)
class Finding:
    position: int  # 1-based, in playlist order
    track: IndexedTrack
    problems: tuple[Problem, ...]

    @property
    def blocking(self) -> bool:
        return any(p in BLOCKING for p in self.problems)


def check_set(
    tracks: Sequence[IndexedTrack],
    *,
    exists: Callable[[IndexedTrack], bool],
    cues: dict[str, int],
    opts: Options,
) -> list[Finding]:
    """One finding per position with a problem. A track listed twice is
    `repeated`; a different copy of a track already in the set is `duplicate`."""
    seen_ids: set[str] = set()
    seen_keys: set[str] = set()
    out: list[Finding] = []
    for pos, t in enumerate(tracks, start=1):
        probs = track_problems(t, exists=exists(t), cues=cues.get(t.id, 0), opts=opts)
        key = duplicate_key(t)
        if t.id in seen_ids:
            probs.append("repeated")
        elif key is not None and key in seen_keys:
            probs.append("duplicate")
        seen_ids.add(t.id)
        if key is not None:
            seen_keys.add(key)
        if probs:
            out.append(Finding(pos, t, tuple(probs)))
    return out
