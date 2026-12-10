"""Which Apple Music tracks are already in Rekordbox? (FR-92). Pure.

Apple Music and Rekordbox usually share files (survey, "Apple Music"), so a
track matches by file path first (NFC, case-folded), then by normalised
artist and title within 2 s, which finds another copy of the same song.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from trackchat.core.track import IndexedTrack, normalise
from trackchat.core.usb_compare import fold
from trackchat.imports.apple_music import MusicTrack

Status = Literal["same_file", "other_copy", "not_in_rekordbox", "video", "no_file"]
LENGTH_TOLERANCE_S = 2


@dataclass(frozen=True)
class Matched:
    track: MusicTrack
    status: Status
    rekordbox_id: str | None = None


def match(music: Sequence[MusicTrack], rekordbox: Iterable[IndexedTrack]) -> list[Matched]:
    by_path: dict[str, str] = {}
    by_name: dict[tuple[str, str], list[IndexedTrack]] = {}
    for t in rekordbox:
        if t.path:
            by_path.setdefault(fold(t.path), t.id)
        by_name.setdefault((normalise(t.artist), normalise(t.title)), []).append(t)
    out: list[Matched] = []
    for m in music:
        if m.is_video:
            out.append(Matched(m, "video"))
        elif not m.path:
            out.append(Matched(m, "no_file"))
        elif (rid := by_path.get(fold(m.path))) is not None:
            out.append(Matched(m, "same_file", rid))
        else:
            near = [
                t
                for t in by_name.get((normalise(m.artist), normalise(m.title)), [])
                if abs(t.length_s - m.length_s) <= LENGTH_TOLERANCE_S
            ]
            if near and normalise(m.title):
                out.append(Matched(m, "other_copy", near[0].id))
            else:
                out.append(Matched(m, "not_in_rekordbox"))
    return out
