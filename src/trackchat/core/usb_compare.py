"""Compare the library with what a USB stick holds (FR-89, D-30). Pure.

The stick side is its `export.pdb` (the library a CDJ-3000 reads). Tracks
are matched by file name and length (Rekordbox copies files under their
own names), then by artist and title within a second. Playlists are matched
by path: the library path, then the path inside the checked folder, then
the bare name when only one stick playlist has it. Names and paths are
compared after Unicode normalisation and case folding, as exFAT and FAT32
ignore case (survey, "USB sticks and Rekordbox sync").
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from trackchat.core.keys import parse_key
from trackchat.core.track import IndexedTrack, normalise
from trackchat.device.pdb import PdbExport, PdbTrack

PlaylistStatus = Literal["same", "different", "missing_on_stick"]
TrackProblem = Literal["not_on_stick", "stale", "file_missing"]
#: Fields compared for a track on both sides, in report order.
FIELDS = ("title", "artist", "album", "genre", "comment", "bpm", "key", "rating")
BPM_TOLERANCE = 0.05
LENGTH_TOLERANCE_S = 1


def fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold().strip()


def basename(path: str) -> str:
    return fold(path.replace("\\", "/").rsplit("/", 1)[-1])


@dataclass(frozen=True)
class LibraryPlaylist:
    path: str
    kind: Literal["playlist", "smart"]
    tracks: Sequence[IndexedTrack]


@dataclass(frozen=True)
class PlaylistDiff:
    path: str
    kind: str
    stick_path: str | None
    status: PlaylistStatus
    to_add: int  # library tracks the stick's playlist lacks
    to_remove: int  # stick entries no longer in the library's playlist
    order_differs: bool  # same tracks, different order (regular playlists only)


@dataclass(frozen=True)
class FieldDiff:
    field: str
    library: str
    stick: str


@dataclass(frozen=True)
class TrackDiff:
    problem: TrackProblem
    track: IndexedTrack | None  # None for a stick track with no library match
    stick: PdbTrack | None
    fields: tuple[FieldDiff, ...] = ()
    playlists: tuple[str, ...] = ()


@dataclass(frozen=True)
class Comparison:
    playlists: list[PlaylistDiff]
    only_on_stick: list[str]  # stick playlist paths no library playlist matched
    tracks: list[TrackDiff]  # not_on_stick, then file_missing, then stale
    totals: dict[str, int] = field(default_factory=dict)

    @property
    def in_sync(self) -> bool:
        return (
            not self.tracks
            and not self.only_on_stick
            and all(p.status == "same" for p in self.playlists)
        )


def match_tracks(library: Sequence[IndexedTrack], stick: Mapping[int, PdbTrack]) -> dict[str, int]:
    """Library track ID -> stick track ID, for the tracks found on the stick."""
    by_file: dict[tuple[str, int], list[int]] = {}
    by_name: dict[tuple[str, str], list[int]] = {}
    for st in stick.values():
        by_file.setdefault((basename(st.file_path), st.length_s), []).append(st.id)
        by_name.setdefault((normalise(st.artist), normalise(st.title)), []).append(st.id)
    out: dict[str, int] = {}
    taken: set[int] = set()
    for t in library:
        if t.id in out:
            continue
        found = next(
            (s for s in by_file.get((basename(t.path), t.length_s), []) if s not in taken), None
        )
        if found is None:
            found = next(
                (
                    s
                    for s in by_name.get((normalise(t.artist), normalise(t.title)), [])
                    if s not in taken and abs(stick[s].length_s - t.length_s) <= LENGTH_TOLERANCE_S
                ),
                None,
            )
        if found is not None:
            out[t.id] = found
            taken.add(found)
    return out


def field_diffs(t: IndexedTrack, s: PdbTrack) -> tuple[FieldDiff, ...]:
    out: list[FieldDiff] = []
    for name in FIELDS:
        if name == "bpm":
            a, b = t.bpm or 0.0, s.bpm or 0.0
            if abs(a - b) > BPM_TOLERANCE:
                out.append(FieldDiff(name, f"{a:g}" if a else "", f"{b:g}" if b else ""))
        elif name == "key":
            ka, kb = t.key, parse_key(s.key)
            if (ka != kb) if (ka and kb) else (fold(t.key_name or "") != fold(s.key)):
                out.append(FieldDiff(name, t.key_name or "", s.key))
        elif name == "rating":
            if t.rating != s.rating:
                out.append(FieldDiff(name, str(t.rating), str(s.rating)))
        else:
            a_s, b_s = getattr(t, name) or "", getattr(s, name) or ""
            if fold(a_s) != fold(b_s):
                out.append(FieldDiff(name, a_s, b_s))
    return tuple(out)


def _pick_stick_playlist(
    lib_path: str,
    root: str | None,
    by_path: Mapping[str, list[int]],
    by_name: Mapping[str, list[int]],
) -> int | None:
    candidates = [lib_path]
    if root and lib_path.startswith(root + "/"):
        candidates.append(lib_path[len(root) + 1 :])
    for c in candidates:
        hits = by_path.get(fold(c), [])
        if len(hits) == 1:
            return hits[0]
    hits = by_name.get(fold(lib_path.rsplit("/", 1)[-1]), [])
    return hits[0] if len(hits) == 1 else None


def compare(
    library: Sequence[LibraryPlaylist],
    stick: PdbExport,
    *,
    root: str | None,
    file_on_stick: Callable[[str], bool],
) -> Comparison:
    """`root` is the library folder checked (None: every playlist matched by path).
    `file_on_stick` says whether a stick path like /Contents/... exists there."""
    paths = stick.playlist_paths()
    lists = {pid: p for pid, p in stick.playlists.items() if not p.is_folder}
    by_path: dict[str, list[int]] = {}
    by_name: dict[str, list[int]] = {}
    for pid in lists:
        by_path.setdefault(fold(paths[pid]), []).append(pid)
        by_name.setdefault(fold(lists[pid].name), []).append(pid)

    all_tracks = list({t.id: t for p in library for t in p.tracks}.values())
    mapping = match_tracks(all_tracks, stick.tracks)

    diffs: list[PlaylistDiff] = []
    matched: set[int] = set()
    held: dict[str, list[str]] = {}
    for p in library:
        for t in p.tracks:
            held.setdefault(t.id, [])
            if p.path not in held[t.id]:
                held[t.id].append(p.path)
        spid = _pick_stick_playlist(p.path, root, by_path, by_name)
        if spid is None or spid in matched:
            diffs.append(
                PlaylistDiff(p.path, p.kind, None, "missing_on_stick", len(p.tracks), 0, False)
            )
            continue
        matched.add(spid)
        on_stick = list(lists[spid].track_ids)
        want = [mapping.get(t.id) for t in p.tracks]
        stick_set = set(on_stick)
        want_set = {w for w in want if w is not None}
        to_add = sum(1 for w in want if w is None or w not in stick_set)
        to_remove = sum(1 for s in on_stick if s not in want_set)
        order = False
        if p.kind == "playlist" and not to_add and not to_remove:
            order = [w for w in want if w is not None] != on_stick
        status: PlaylistStatus = "same" if not (to_add or to_remove or order) else "different"
        diffs.append(PlaylistDiff(p.path, p.kind, paths[spid], status, to_add, to_remove, order))

    if root is None:
        only = [paths[pid] for pid in lists if pid not in matched]
    else:
        parents = {lists[pid].parent_id for pid in matched}
        only = [
            paths[pid] for pid in lists if pid not in matched and lists[pid].parent_id in parents
        ]

    tracks: list[TrackDiff] = []
    for t in all_tracks:
        sid = mapping.get(t.id)
        pls = tuple(held.get(t.id, ()))
        if sid is None:
            tracks.append(TrackDiff("not_on_stick", t, None, playlists=pls))
            continue
        st = stick.tracks[sid]
        if not file_on_stick(st.file_path):
            tracks.append(TrackDiff("file_missing", t, st, playlists=pls))
        f = field_diffs(t, st)
        if f:
            tracks.append(TrackDiff("stale", t, st, fields=f, playlists=pls))
    rank = {"not_on_stick": 0, "file_missing": 1, "stale": 2}
    tracks.sort(
        key=lambda d: (
            rank[d.problem],
            fold(d.track.artist if d.track else ""),
            fold(d.track.title if d.track else ""),
        )
    )

    totals = {
        "same": sum(d.status == "same" for d in diffs),
        "different": sum(d.status == "different" for d in diffs),
        "missing_on_stick": sum(d.status == "missing_on_stick" for d in diffs),
        "only_on_stick": len(only),
        "not_on_stick": sum(d.problem == "not_on_stick" for d in tracks),
        "file_missing": sum(d.problem == "file_missing" for d in tracks),
        "stale": sum(d.problem == "stale" for d in tracks),
    }
    return Comparison(playlists=diffs, only_on_stick=sorted(only), tracks=tracks, totals=totals)
