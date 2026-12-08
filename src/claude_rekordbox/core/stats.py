"""Library statistics (spec §8.1, FR-16). Pure."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import date, timedelta

from claude_rekordbox.core.track import IndexedTrack

BPM_BUCKET = 5
RECENT_DAYS = 30


def bpm_bucket(bpm: float | None) -> str:
    if not bpm:
        return "none"
    lo = int(bpm // BPM_BUCKET * BPM_BUCKET)
    return f"{lo}-{lo + BPM_BUCKET - 1}"


def counts(tracks: Sequence[IndexedTrack]) -> dict[str, Counter[str]]:
    """Counters by genre, key (Camelot), BPM bucket, format and rating."""
    return {
        "genre": Counter(t.genre.strip() or "(none)" for t in tracks),
        "key": Counter(t.key.camelot if t.key else "(none)" for t in tracks),
        "bpm": Counter(bpm_bucket(t.bpm) for t in tracks),
        "format": Counter(t.format for t in tracks),
        "rating": Counter(str(t.rating) for t in tracks),
    }


def never_played(tracks: Sequence[IndexedTrack]) -> int:
    return sum(t.play_count == 0 for t in tracks)


def added_recently(tracks: Sequence[IndexedTrack], today: date, days: int = RECENT_DAYS) -> int:
    cutoff = today - timedelta(days=days)
    return sum(t.added is not None and t.added >= cutoff for t in tracks)
