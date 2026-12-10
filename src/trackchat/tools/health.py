"""`check_library` and `get_library_stats` (spec §8.1, §9.4, FR-16, FR-40 to FR-42)."""

from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path
from typing import Literal

from trackchat.core import filter as core_filter
from trackchat.core import stats
from trackchat.core.duplicates import duplicate_groups, untagged_reasons
from trackchat.core.keys import all_keys
from trackchat.core.track import IndexedTrack
from trackchat.errors import ErrorCode, PluginError
from trackchat.library.index import LibraryIndex
from trackchat.library.session import Library
from trackchat.models.health import (
    Bucket,
    DuplicateCopy,
    DuplicateGroup,
    LibraryCheck,
    LibraryStats,
    MissingFile,
    UntaggedTrack,
)
from trackchat.models.query import TrackQuery
from trackchat.progress import step
from trackchat.runtime import Runtime
from trackchat.tools.search import _check_tags, _echo, resolve, summary

Check = Literal["missing_files", "duplicates", "untagged"]
ALL_CHECKS: tuple[Check, ...] = ("missing_files", "duplicates", "untagged")
TOP_GENRES = 30


def _scoped(lib: Library, idx: LibraryIndex, scope: TrackQuery | None) -> list[IndexedTrack]:
    """Every track the scope matches (its limit, offset and sort are ignored)."""
    if scope is None:
        return list(idx.tracks)
    _echo(scope, 1)
    _check_tags(idx, scope)
    return core_filter.search(idx.tracks, scope, resolve(lib, idx, scope))


def _missing(t: IndexedTrack) -> bool:
    return not t.path or not Path(t.path).is_file()


def _copy(t: IndexedTrack) -> DuplicateCopy:
    return DuplicateCopy(
        id=t.id,
        artist=t.artist,
        title=t.title,
        format=t.format,
        bitrate=t.bitrate,
        length_s=t.length_s,
        play_count=t.play_count,
        playlist_count=len(set(t.playlist_ids)),
        my_tag_count=len(t.my_tags),
        added=t.added.isoformat() if t.added else None,
        path=t.path,
    )


def check_library(
    rt: Runtime,
    checks: list[Check] | None = None,
    scope: TrackQuery | None = None,
    strict_duplicates: bool = False,
    offset: int = 0,
    limit: int | None = None,
) -> LibraryCheck:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    wanted = list(dict.fromkeys(checks or ALL_CHECKS))
    if offset < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "offset must be 0 or more")
    page = min(limit or state.config.page_size, state.config.page_size)
    tracks = _scoped(lib, idx, scope)
    end = offset + page
    result = LibraryCheck(checked_tracks=len(tracks), totals={}, offset=offset, limit=page)
    if "missing_files" in wanted:
        step(f"Looking for the audio file of each of {len(tracks)} tracks")
        missing = [t for t in tracks if _missing(t)]
        step(f"{len(missing)} file(s) missing")
        result.totals["missing_files"] = len(missing)
        result.missing_files = [
            MissingFile(track=summary(t), path=t.path) for t in missing[offset:end]
        ]
    if "duplicates" in wanted:
        groups = duplicate_groups(tracks, strict_duplicates)
        step(f"Compared tracks for duplicates: {len(groups)} group(s)")
        result.totals["duplicates"] = len(groups)
        result.duplicates = [
            DuplicateGroup(key=g.key, reason=g.reason, copies=[_copy(t) for t in g.tracks])
            for g in groups[offset:end]
        ]
    if "untagged" in wanted:
        found = [(t, r) for t in tracks if (r := untagged_reasons(t))]
        step(f"Checked tags: {len(found)} track(s) missing some")
        result.totals["untagged"] = len(found)
        result.untagged_by_reason = dict(Counter(x for _, r in found for x in r).most_common())
        result.untagged = [
            UntaggedTrack(track=summary(t), missing=list(r)) for t, r in found[offset:end]
        ]
    return result


def _scope_echo(scope: TrackQuery | None) -> dict[str, object]:
    if scope is None:
        return {}
    echo = _echo(scope, 1)
    echo.pop("limit", None)
    return echo


def _buckets(counter: Counter[str], order: list[str] | None = None) -> list[Bucket]:
    if order is None:
        return [Bucket(value=k, count=n) for k, n in counter.most_common()]
    rest = sorted(k for k in counter if k not in order)
    return [Bucket(value=k, count=counter[k]) for k in [*order, *rest] if counter[k]]


def get_library_stats(rt: Runtime, scope: TrackQuery | None = None) -> LibraryStats:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    tracks = _scoped(lib, idx, scope)
    c = stats.counts(tracks)
    genres = c["genre"].most_common()
    by_genre = [Bucket(value=k, count=n) for k, n in genres[:TOP_GENRES]]
    if len(genres) > TOP_GENRES:
        by_genre.append(Bucket(value="(other)", count=sum(n for _, n in genres[TOP_GENRES:])))
    bpm_order = sorted((k for k in c["bpm"] if k != "none"), key=lambda k: int(k.split("-")[0]))
    return LibraryStats(
        total=len(tracks),
        total_length_s=sum(t.length_s for t in tracks),
        never_played=stats.never_played(tracks),
        added_last_30_days=stats.added_recently(tracks, date.today()),
        by_genre=by_genre,
        by_key=_buckets(c["key"], [k.camelot for k in sorted(all_keys())]),
        by_bpm=_buckets(c["bpm"], [*bpm_order, "none"]),
        by_format=_buckets(c["format"]),
        by_rating=_buckets(c["rating"], [str(i) for i in range(6)]),
        scope_echo=_scope_echo(scope),
    )
