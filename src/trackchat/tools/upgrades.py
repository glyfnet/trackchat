"""Shopping for better copies and new music in a store (spec §8.6, §9.17,
FR-99 to FR-102, D-34).

`find_upgrades`, `rank_artists` and `match_downloads` only read.
`plan_upgrade_files` is a plan: `apply_plan` points each track at its new
file. Nothing here searches or downloads from a store: the user does that.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from trackchat.core import quality, upgrades
from trackchat.core.track import IndexedTrack
from trackchat.core.upgrades import ArtistSort, Target
from trackchat.errors import ErrorCode, PluginError
from trackchat.imports import audio_files
from trackchat.library import writes_rbe
from trackchat.library.reads import share_files
from trackchat.library.writes_rbe import EditSpec
from trackchat.models.plan import Change, Plan, Skip
from trackchat.models.query import TrackQuery
from trackchat.models.upgrades import (
    ArtistInfo,
    ArtistList,
    DownloadedFile,
    DownloadMatches,
    UpgradeCandidate,
    UpgradeList,
    UpgradePair,
)
from trackchat.progress import step
from trackchat.runtime import Runtime
from trackchat.safety.plans import Outcome
from trackchat.tools.collection import SKIP_HINTS
from trackchat.tools.edit import label
from trackchat.tools.health import _scope_echo, _scoped
from trackchat.tools.safety import register_plan
from trackchat.tools.search import summary

MAX_FILES = 500
MAX_PAIRS = 200
_ORDER = {
    "upgrade": 0,
    "new_known_artist": 1,
    "new": 2,
    "other_version": 3,
    "same_or_worse": 4,
    "unreadable": 5,
}


def _page(offset: int, limit: int | None, page_size: int) -> int:
    if offset < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "offset must be 0 or more")
    return min(limit or page_size, page_size)


def _exists(t: IndexedTrack) -> bool:
    return bool(t.path) and Path(t.path).is_file()


def find_upgrades(
    rt: Runtime,
    target: Target = "320",
    scope: TrackQuery | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> UpgradeList:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    page = _page(offset, limit, state.config.page_size)
    tracks = _scoped(lib, idx, scope)
    found = upgrades.upgrade_candidates(tracks, target)
    # A better copy already in the library meets the target: no need to buy it.
    audit = quality.audit([c.track for c in found], idx.tracks, min_bitrate=10_000, exists=_exists)
    better = {
        f.track.id: good[0].id
        for f in audit
        if (good := [c for c in f.better_copies if not upgrades.needs_upgrade(c, target)])
    }
    return UpgradeList(
        target=target,
        checked_tracks=len(tracks),
        total=len(found),
        in_playlists=sum(1 for c in found if c.playlist_count),
        with_better_copy=len(better),
        tracks=[
            UpgradeCandidate(
                track=summary(c.track),
                format=c.track.format,
                bitrate=c.track.bitrate,
                playlist_count=c.playlist_count,
                search=upgrades.search_phrase(c.track),
                better_copy_id=better.get(c.track.id),
            )
            for c in found[offset : offset + page]
        ],
        offset=offset,
        limit=page,
        scope_echo=_scope_echo(scope),
    )


def rank_artists(
    rt: Runtime,
    sort: ArtistSort = "plays",
    include_remixers: bool = True,
    min_tracks: int = 1,
    scope: TrackQuery | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> ArtistList:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    page = _page(offset, limit, state.config.page_size)
    tracks = _scoped(lib, idx, scope)
    found = [
        a
        for a in upgrades.artists(tracks, include_remixers=include_remixers, sort=sort)
        if len(a.tracks) >= min_tracks
    ]
    return ArtistList(
        sort=sort,
        checked_tracks=len(tracks),
        total=len(found),
        artists=[
            ArtistInfo(
                name=a.name,
                tracks=len(a.tracks),
                plays=a.plays,
                rated=a.rated,
                newest_year=a.newest_year,
                owned=sorted({t.title for t in a.tracks if t.title}, key=str.casefold)[:5],
                search=a.name,
            )
            for a in found[offset : offset + page]
        ],
        offset=offset,
        limit=page,
        scope_echo=_scope_echo(scope),
    )


def match_downloads(
    rt: Runtime,
    paths: list[str],
    recurse: bool = False,
    offset: int = 0,
    limit: int | None = None,
) -> DownloadMatches:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    page = _page(offset, limit, state.config.page_size)
    if not paths:
        raise PluginError(ErrorCode.INVALID_INPUT, "give at least one file or folder")
    given = [Path(p).expanduser() for p in paths]
    missing = [str(p) for p in given if not p.exists()]
    if missing:
        raise PluginError(ErrorCode.NOT_FOUND, f"no such file or folder: {missing[0]}")
    files = audio_files.audio_paths(given, recurse)
    if not files:
        hint = "" if recurse else " (recurse=true looks in subfolders)"
        raise PluginError(ErrorCode.INVALID_INPUT, f"no audio files found{hint}")
    if len(files) > MAX_FILES:
        raise PluginError(
            ErrorCode.INVALID_INPUT, f"{len(files)} audio files: at most {MAX_FILES} per call"
        )
    step(f"Reading the tags of {len(files)} downloaded files")
    read = [audio_files.read(f) for f in files]
    step(f"Matching them against {len(idx.tracks)} tracks in the library")
    found = upgrades.match_downloads(read, idx.tracks)
    totals = Counter(m.status for m in found)
    step(", ".join(f"{n} {s.replace('_', ' ')}" for s, n in totals.most_common()))
    found.sort(key=lambda m: (_ORDER[m.status], m.file.path.casefold()))
    return DownloadMatches(
        files=len(found),
        totals=dict(totals),
        matches=[
            DownloadedFile(
                path=m.file.path,
                artist=m.file.artist,
                title=m.file.title,
                format=m.file.format,
                bitrate=m.file.bitrate,
                length_s=m.file.length_s,
                status=m.status,
                track=summary(m.track) if m.track else None,
                track_format=m.track.format if m.track else None,
                track_bitrate=m.track.bitrate if m.track else None,
                versions=[summary(v) for v in m.versions],
            )
            for m in found[offset : offset + page]
        ],
        offset=offset,
        limit=page,
        upgrade_pairs=[
            UpgradePair(track_id=m.track.id, path=m.file.path)
            for m in found
            if m.status == "upgrade" and m.track is not None
        ],
        import_paths=[m.file.path for m in found if m.status in ("new", "new_known_artist")],
    )


def plan_upgrade_files(
    rt: Runtime, pairs: list[UpgradePair], allow_length_change: bool = False
) -> Plan:
    """Point each track at its better file (FR-102). The track keeps its row, so
    its playlists, My Tags, cues, history and rating stay; rekordbox-edit
    rewrites the file name, size, format, bitrate and sample rate from the new
    file, and the path inside its analysis files."""
    if not pairs:
        raise PluginError(ErrorCode.INVALID_INPUT, "give at least one track and file")
    if len(pairs) > MAX_PAIRS:
        raise PluginError(ErrorCode.INVALID_INPUT, f"at most {MAX_PAIRS} tracks per plan")
    ids = [p.track_id for p in pairs]
    if len(set(ids)) != len(ids):
        raise PluginError(ErrorCode.INVALID_INPUT, "each track can be given only once")
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    unknown = [i for i in ids if i not in idx.by_id]
    if unknown:
        raise PluginError(ErrorCode.NOT_FOUND, f"no track with ID {unknown[0]}")

    step(f"Checking {len(pairs)} new file(s) against their tracks")
    specs: list[tuple[str, EditSpec, list[Any]]] = []
    changes: list[Change] = []
    skipped: list[Skip] = []
    for p in pairs:
        new_path = str(Path(p.path).expanduser())
        spec = EditSpec("FolderPath", new_path, None, False, allow_length_change)
        ops, skips = writes_rbe.plan_edit(lib.db(), [p.track_id], spec)
        skipped.extend(skips)
        if not ops:
            continue
        specs.append((p.track_id, spec, ops))
        t = idx.by_id[p.track_id]
        new = audio_files.read(Path(new_path))
        changes.append(
            Change(
                track_id=p.track_id,
                label=label(t, p.track_id),
                field="file",
                before=f"{_quality(t)}: {t.path}",
                after=f"{_quality(new)}: {new_path}",
            )
        )
    warnings = [
        f"{r}: {SKIP_HINTS[r]}".replace("allow_mismatch", "allow_length_change")
        for r in sorted({s.reason for s in skipped})
        if r in SKIP_HINTS
    ]
    if changes:
        warnings.append(
            "The old files stay on disk. Rekordbox keeps each track's analysis: check "
            "the beat grid and cues of upgraded tracks, and re-analyse any that are off."
        )
    if allow_length_change:
        warnings.append("Cues and beat grids may be out of place where the length changed.")
    affected = [tid for tid, _, _ in specs]

    def run(db: Any) -> Outcome:
        """One rekordbox-edit edit per track (each new path differs); each commits."""
        applied, skips = 0, []
        for tid, spec, ops in specs:
            done = writes_rbe.apply_edit(db, [tid], spec, ops)
            applied += done.applied
            skips.extend(done.skipped)
        return Outcome(applied=applied, skipped=skips)

    return register_plan(
        rt,
        lib,
        state,
        kind="upgrade",
        summary=f"Point {len(changes)} track(s) at better files",
        changes=changes,
        affected_count=len(changes),
        engine="rbe",
        run=run,
        skipped=skipped,
        warnings=warnings,
        share_files=share_files(lib.db(), affected),
    )


def _quality(t: IndexedTrack) -> str:
    if quality.lossless(t):
        return t.format.upper()
    return f"{t.format.upper()} {t.bitrate} kbps" if t.bitrate else t.format.upper()
