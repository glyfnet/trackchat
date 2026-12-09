"""Filter and sort indexed tracks with a TrackQuery (spec §7.1, D-06). Pure.

Name lookups that need the library (playlists) are resolved by the caller
and passed in as ID sets.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from trackchat.core.keys import Key, compatible, parse_key
from trackchat.core.track import IndexedTrack, normalise
from trackchat.errors import ErrorCode, PluginError
from trackchat.models.query import SortSpec, TrackQuery

Predicate = Callable[[IndexedTrack], bool]


def resolve_key(value: str) -> Key:
    key = parse_key(value)
    if key is None:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"unknown key {value!r}: use Camelot (8A) or classic (Am, F#m, Db)",
        )
    return key


@dataclass(frozen=True)
class Resolved:
    """Library lookups done before filtering."""

    #: Union of track IDs in `in_playlists`, or None when that filter is unset.
    playlist_members: frozenset[str] | None = None
    #: Tracks in a history session on or after `played_since` / `not_played_since`.
    played_since: frozenset[str] | None = None
    not_played_since: frozenset[str] | None = None
    #: Track ID -> `fuzzy_text` score (core/textsearch.py), or None when that filter is unset.
    text_scores: Mapping[str, float] | None = None


def _any_substring(needles: Iterable[str], hay: str) -> bool:
    return any(n in hay for n in needles)


def _field_matches(name: str, values: list[str]) -> Predicate:
    return lambda t: _any_substring(values, t.n[name])


def _bpm_in(bpm: float, lo: float | None, hi: float | None) -> bool:
    return (lo is None or bpm >= lo) and (hi is None or bpm <= hi)


def _bounds(
    preds: list[Predicate],
    get: Callable[[IndexedTrack], int],
    lo: int | None,
    hi: int | None,
) -> None:
    if lo is not None:
        preds.append(lambda t: get(t) >= lo)
    if hi is not None:
        preds.append(lambda t: get(t) <= hi)


def predicates(q: TrackQuery, r: Resolved) -> list[Predicate]:
    preds: list[Predicate] = []

    if q.text:
        words = normalise(q.text).split()
        preds.append(lambda t: all(w in t.n["text"] for w in words))
    if q.fuzzy_text is not None:
        if r.text_scores is None:
            raise PluginError(ErrorCode.INTERNAL, "fuzzy_text was not resolved")
        scores = r.text_scores
        preds.append(lambda t: t.id in scores)
    for name in ("title", "artist", "album", "genre", "label", "comment"):
        values = [normalise(v) for v in getattr(q, name) if normalise(v)]
        if values:
            preds.append(_field_matches(name, values))

    if q.bpm_min is not None or q.bpm_max is not None:
        lo, hi = q.bpm_min, q.bpm_max
        ranges = [(lo, hi)]
        if q.bpm_include_half_double:
            ranges.append((lo / 2 if lo is not None else None, hi / 2 if hi is not None else None))
            ranges.append((lo * 2 if lo is not None else None, hi * 2 if hi is not None else None))
        preds.append(lambda t: t.bpm is not None and any(_bpm_in(t.bpm, a, b) for a, b in ranges))

    if q.keys:
        wanted = frozenset(resolve_key(k) for k in q.keys)
        preds.append(lambda t: t.key in wanted)
    if q.compatible_with_key:
        compat = compatible(resolve_key(q.compatible_with_key))
        preds.append(lambda t: t.key in compat)

    _bounds(preds, lambda t: t.rating, q.rating_min, q.rating_max)
    if q.colours:
        colours = {normalise(c) for c in q.colours}
        preds.append(lambda t: normalise(t.colour) in colours)

    if q.my_tags_all:
        need = {normalise(x) for x in q.my_tags_all}
        preds.append(lambda t: need <= {normalise(x) for x in t.my_tags})
    if q.my_tags_any:
        some = {normalise(x) for x in q.my_tags_any}
        preds.append(lambda t: bool(some & {normalise(x) for x in t.my_tags}))
    if q.my_tags_none:
        none = {normalise(x) for x in q.my_tags_none}
        preds.append(lambda t: not none & {normalise(x) for x in t.my_tags})

    if r.playlist_members is not None:
        members = r.playlist_members
        preds.append(lambda t: t.id in members)
    if r.played_since is not None:
        played = r.played_since
        preds.append(lambda t: t.id in played)
    if r.not_played_since is not None:
        recent = r.not_played_since
        preds.append(lambda t: t.id not in recent)
    if q.not_in_any_playlist:
        preds.append(lambda t: not t.playlist_ids)
    if q.formats:
        formats = set(q.formats)
        preds.append(lambda t: t.format in formats)
    if q.analysed is not None:
        analysed = q.analysed
        preds.append(lambda t: t.analysed == analysed)

    if q.added_after is not None or q.added_before is not None:
        after, before = q.added_after, q.added_before
        preds.append(
            lambda t: (
                t.added is not None
                and (after is None or t.added >= after)
                and (before is None or t.added <= before)
            )
        )
    _bounds(preds, lambda t: t.play_count, q.play_count_min, q.play_count_max)
    _bounds(preds, lambda t: t.length_s, q.length_min_s, q.length_max_s)
    if q.track_ids:
        ids = set(q.track_ids)
        preds.append(lambda t: t.id in ids)
    if q.exclude_track_ids:
        excluded = set(q.exclude_track_ids)
        preds.append(lambda t: t.id not in excluded)
    return preds


DEFAULT_SORT = [SortSpec(key="artist"), SortSpec(key="title")]

_SORT_VALUE: dict[str, Callable[[IndexedTrack], Any]] = {
    "bpm": lambda t: t.bpm,
    "key": lambda t: (t.key.number, t.key.letter) if t.key else None,
    "artist": lambda t: t.n["artist"] or None,
    "title": lambda t: t.n["title"] or None,
    "added": lambda t: t.added,
    "rating": lambda t: t.rating,
    "play_count": lambda t: t.play_count,
    "length": lambda t: t.length_s,
}


def sort_tracks(tracks: list[IndexedTrack], sort: Sequence[SortSpec]) -> list[IndexedTrack]:
    """Stable multi-key sort; missing values always go last; ties broken by ID."""
    out = sorted(tracks, key=lambda t: t.id)
    for spec in reversed(list(sort) or DEFAULT_SORT):
        get = _SORT_VALUE[spec.key]
        present = [t for t in out if get(t) is not None]
        missing = [t for t in out if get(t) is None]
        present.sort(key=get, reverse=spec.order == "desc")
        out = present + missing
    return out


def search(
    tracks: Iterable[IndexedTrack], q: TrackQuery, r: Resolved | None = None
) -> list[IndexedTrack]:
    r = r or Resolved()
    preds = predicates(q, r)
    matched = [t for t in tracks if all(p(t) for p in preds)]
    ordered = sort_tracks(matched, q.sort)
    if q.fuzzy_text is not None and not q.sort and r.text_scores is not None:
        scores = r.text_scores
        ordered.sort(key=lambda t: -scores[t.id])  # stable: ties stay by artist, title
    return ordered
