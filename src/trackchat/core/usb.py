"""USB readiness: is everything that goes on a stick ready, and does it fit? (FR-88). Pure.

TrackChat never writes to a USB stick (D-29): Rekordbox exports and syncs it.
This checks the playlists the user is about to sync. Each playlist gets the
gig-ready rules (§9.5); each track is counted once however many playlists
hold it, for the size total and the list of tracks to fix.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from trackchat.core import gig
from trackchat.core.track import IndexedTrack

#: The largest file FAT32 can hold (4 GiB - 1). exFAT and HFS+ have no such limit.
FAT32_MAX_BYTES = 4 * 1024**3 - 1
#: Room left on the stick for Rekordbox's analysis files, artwork and databases.
HEADROOM = 0.05
#: A warning only: the stick may be exFAT or HFS+.
TOO_BIG = "too_big_for_fat32"
#: Every problem in report order: the gig problems, then the USB one.
PROBLEM_ORDER: tuple[str, ...] = (*gig.PROBLEM_ORDER, TOO_BIG)
#: Only these apply to a single playlist's order, so they are counted per playlist.
PER_PLAYLIST = frozenset({"repeated", "duplicate"})


@dataclass(frozen=True)
class PlaylistReport:
    path: str
    track_count: int
    ready: bool
    totals: dict[str, int]


@dataclass(frozen=True)
class TrackFinding:
    track: IndexedTrack
    problems: tuple[str, ...]
    blocking: bool
    file_bytes: int | None
    playlists: tuple[str, ...]  # paths of the playlists that hold it, in check order


@dataclass(frozen=True)
class Report:
    playlists: list[PlaylistReport]
    track_count: int  # unique tracks across all playlists
    total_bytes: int  # files that exist
    total_length_s: int
    capacity_bytes: int | None
    fits: bool | None
    ready: bool
    totals: dict[str, int]
    findings: list[TrackFinding]  # blocking first, then by artist and title


def fits(total_bytes: int, capacity_bytes: int | None) -> bool | None:
    if capacity_bytes is None:
        return None
    return total_bytes <= capacity_bytes * (1 - HEADROOM)


def check_stick(
    playlists: Sequence[tuple[str, Sequence[IndexedTrack]]],
    *,
    file_size: Callable[[IndexedTrack], int | None],
    cues: dict[str, int],
    opts: gig.Options,
    capacity_bytes: int | None = None,
) -> Report:
    """`file_size` is None for a file that isn't there."""
    sizes: dict[str, int | None] = {}
    tracks: dict[str, IndexedTrack] = {}
    held_by: dict[str, list[str]] = {}
    reports: list[PlaylistReport] = []
    per_playlist: Counter[str] = Counter()
    for path, members in playlists:
        for t in members:
            if t.id not in sizes:
                sizes[t.id] = file_size(t)
                tracks[t.id] = t
            holders = held_by.setdefault(t.id, [])
            if path not in holders:
                holders.append(path)
        found = gig.check_set(
            members, exists=lambda t: sizes[t.id] is not None, cues=cues, opts=opts
        )
        counts = Counter(p for f in found for p in f.problems)
        per_playlist.update({p: n for p, n in counts.items() if p in PER_PLAYLIST})
        reports.append(
            PlaylistReport(
                path=path,
                track_count=len(members),
                ready=not any(f.blocking for f in found),
                totals={p: counts[p] for p in gig.PROBLEM_ORDER if counts[p]},
            )
        )

    findings: list[TrackFinding] = []
    for tid, t in tracks.items():
        size = sizes[tid]
        probs: list[str] = list(
            gig.track_problems(t, exists=size is not None, cues=cues.get(tid, 0), opts=opts)
        )
        if size is not None and size > FAT32_MAX_BYTES:
            probs.append(TOO_BIG)
        if probs:
            findings.append(
                TrackFinding(
                    track=t,
                    problems=tuple(probs),
                    blocking=any(p in gig.BLOCKING for p in probs),
                    file_bytes=size,
                    playlists=tuple(held_by[tid]),
                )
            )
    findings.sort(
        key=lambda f: (not f.blocking, f.track.artist.casefold(), f.track.title.casefold())
    )

    track_counts: Counter[str] = Counter(p for f in findings for p in f.problems)
    track_counts.update(per_playlist)
    total_bytes = sum(s for s in sizes.values() if s is not None)
    return Report(
        playlists=reports,
        track_count=len(tracks),
        total_bytes=total_bytes,
        total_length_s=sum(t.length_s for t in tracks.values()),
        capacity_bytes=capacity_bytes,
        fits=fits(total_bytes, capacity_bytes),
        ready=not any(f.blocking for f in findings),
        totals={p: track_counts[p] for p in PROBLEM_ORDER if track_counts[p]},
        findings=findings,
    )
