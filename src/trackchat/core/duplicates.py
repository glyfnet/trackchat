"""Duplicates and untagged tracks (spec §9.4, FR-41, FR-42). Pure."""

from __future__ import annotations

import ntpath
import posixpath
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from trackchat.core.track import IndexedTrack, normalise

#: Version tags that usually mean the same recording; dropped unless strict.
_VERSION_TAGS = re.compile(r"\s*[\(\[]\s*(original|extended)\s+mix\s*[\)\]]")

UntaggedReason = Literal["no_artist", "no_genre", "no_bpm", "no_key", "not_analysed"]


def duplicate_key(t: IndexedTrack, strict: bool = False) -> str | None:
    """Normalised "artist - title", or None when either is empty."""
    artist, title = normalise(t.artist), normalise(t.title)
    if not strict:
        title = normalise(_VERSION_TAGS.sub("", title))
    if not artist or not title:
        return None
    return f"{artist} - {title}"


def path_key(path: str) -> str | None:
    """A file path compared the way its platform would (case-folded for Windows paths)."""
    if not path:
        return None
    if re.match(r"^[A-Za-z]:[\\/]", path) or "\\" in path:
        return ntpath.normcase(ntpath.normpath(path))
    return posixpath.normpath(path)


@dataclass(frozen=True)
class Group:
    key: str
    reason: Literal["same_name", "same_file", "same_audio"]
    tracks: tuple[IndexedTrack, ...]


def duplicate_groups(tracks: Iterable[IndexedTrack], strict: bool = False) -> list[Group]:
    """Groups of 2+ tracks with the same file, then the same artist and title.

    A set of tracks that shares a file is reported once as same_file and not
    again as same_name. Groups come largest first, then by key.
    """
    by_path: dict[str, list[IndexedTrack]] = defaultdict(list)
    by_name: dict[str, list[IndexedTrack]] = defaultdict(list)
    for t in tracks:
        if (p := path_key(t.path)) is not None:
            by_path[p].append(t)
        if (k := duplicate_key(t, strict)) is not None:
            by_name[k].append(t)
    out: list[Group] = []
    file_sets: set[frozenset[str]] = set()
    for key, ts in by_path.items():
        if len(ts) > 1:
            out.append(Group(key, "same_file", tuple(sorted(ts, key=lambda t: t.id))))
            file_sets.add(frozenset(t.id for t in ts))
    for key, ts in by_name.items():
        if len(ts) > 1 and frozenset(t.id for t in ts) not in file_sets:
            out.append(Group(key, "same_name", tuple(sorted(ts, key=lambda t: t.id))))
    return sorted(out, key=lambda g: (-len(g.tracks), g.reason, g.key))


def audio_groups(
    tracks: Iterable[IndexedTrack], sizes: dict[str, int], known: list[Group]
) -> list[Group]:
    """Groups of 2+ tracks with the same length and file size whose tags differ (FR-96).

    Two different recordings almost never share both the length in seconds and
    the exact byte count, so this finds copies retagged by hand or by a store.
    A set already inside a reported group (same file or same name) is left out.
    """
    by_audio: dict[tuple[int, int], list[IndexedTrack]] = defaultdict(list)
    for t in tracks:
        size = sizes.get(t.id, 0)
        if size > 0 and t.length_s > 0:
            by_audio[(t.length_s, size)].append(t)
    covered = [frozenset(x.id for x in g.tracks) for g in known]
    out = []
    for (length, size), ts in by_audio.items():
        ids = frozenset(t.id for t in ts)
        if len(ts) > 1 and not any(ids <= c for c in covered):
            key = f"{length} s, {size} bytes"
            out.append(Group(key, "same_audio", tuple(sorted(ts, key=lambda t: t.id))))
    return sorted(out, key=lambda g: (-len(g.tracks), g.key))


def untagged_reasons(t: IndexedTrack) -> list[UntaggedReason]:
    """Which tags are missing. not_analysed is fixed in Rekordbox, the rest by editing."""
    out: list[UntaggedReason] = []
    if not t.artist.strip():
        out.append("no_artist")
    if not t.genre.strip():
        out.append("no_genre")
    if not t.bpm:
        out.append("no_bpm")
    if t.key is None and not t.key_name:
        out.append("no_key")
    if not t.analysed:
        out.append("not_analysed")
    return out
