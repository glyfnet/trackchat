"""`plan_relink`, `plan_remove_tracks`, `plan_import` (spec §8.2, FR-25, FR-43, FR-44, D-19)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from trackchat.core.playlists import resolve_playlist
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import writes_prb, writes_rbe
from trackchat.library.reads import my_tag_rows, share_files
from trackchat.library.writes_rbe import EditSpec
from trackchat.models.plan import Change, Plan
from trackchat.models.query import TrackQuery
from trackchat.runtime import Runtime
from trackchat.safety.plans import Outcome
from trackchat.tools.edit import label
from trackchat.tools.my_tags import resolve_adds
from trackchat.tools.safety import register_plan
from trackchat.tools.search import resolve_track_ids

SKIP_HINTS = {
    "file_not_found": "the new file isn't there (allow_missing=true writes the path anyway)",
    "length_mismatch": "the new file's length differs and the track has cues or analysis "
    "(allow_mismatch=true relinks anyway)",
    "unknown_file_type": "the new file isn't audio Rekordbox can play",
}


def plan_relink(
    rt: Runtime,
    match: str,
    replace: str,
    track_ids: list[str] | None = None,
    query: TrackQuery | None = None,
    allow_missing: bool = False,
    allow_mismatch: bool = False,
) -> Plan:
    """Point tracks at moved files by replacing part of their path (FR-25)."""
    if not match:
        raise PluginError(ErrorCode.INVALID_INPUT, "match must not be empty")
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    ids = resolve_track_ids(rt, track_ids, query)
    spec = EditSpec("FolderPath", replace, match, allow_missing, allow_mismatch)
    ops, skipped = writes_rbe.plan_edit(lib.db(), ids, spec)
    changes = [
        Change(
            track_id=op.id,
            label=label(idx.by_id.get(op.id), op.id),
            field="path",
            before=op.track.FolderPath,
            after=op.new_value,
        )
        for op in ops
    ]
    reasons = sorted({s.reason for s in skipped})
    warnings = [f"{r}: {SKIP_HINTS[r]}" for r in reasons if r in SKIP_HINTS]
    if allow_missing:
        warnings.append("Tracks whose new file is missing will show as missing in Rekordbox.")
    if allow_mismatch:
        warnings.append("Cues and beat grids may be out of place where the file's length changed.")
    affected = [op.id for op in ops]
    return register_plan(
        rt,
        lib,
        state,
        kind="relink",
        summary=f"Relink {len(ops)} track(s): replace {match!r} with {replace!r} in the path",
        changes=changes,
        affected_count=len(ops),
        engine="rbe",
        run=lambda db: writes_rbe.apply_edit(db, affected, spec, ops),
        skipped=skipped,
        warnings=warnings,
        share_files=share_files(lib.db(), affected),
    )


def plan_remove_tracks(rt: Runtime, track_ids: list[str], delete_files: bool = False) -> Plan:
    """Remove tracks from the collection; deleting their files needs its own yes (FR-43)."""
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    ids = resolve_track_ids(rt, track_ids, None)
    ops, skipped = writes_rbe.plan_remove(lib.db(), ids, delete_files)
    changes = []
    for op in ops:
        t = idx.by_id.get(op.id)
        where = sorted(idx.paths[p] for p in t.playlist_ids if p in idx.paths) if t else []
        changes.append(
            Change(
                track_id=op.id,
                label=label(t, op.id),
                field="collection",
                before=f"in {len(where)} playlist(s), {len(t.my_tags) if t else 0} My Tag(s)",
                after="removed" + (", file deleted" if delete_files else ""),
            )
        )
    removed = [op.id for op in ops]
    warnings = [
        "Removed tracks lose their cues, analysis, play history, playlist entries and My "
        "Tags. The backup can bring them back.",
    ]
    if delete_files:
        warnings.append(
            "The audio files will be deleted from disk. The backup does NOT keep audio files, "
            "so this can't be undone by plan_restore."
        )
    return register_plan(
        rt,
        lib,
        state,
        kind="remove",
        summary=f"Remove {len(ops)} track(s) from the collection"
        + (" and delete their audio files" if delete_files else " (files stay on disk)"),
        changes=changes,
        affected_count=len(ops),
        engine="rbe",
        run=lambda db: writes_rbe.apply_remove(db, removed, delete_files, ops),
        skipped=skipped,
        warnings=warnings,
        needs_file_delete_confirmation=delete_files,
        share_files=share_files(lib.db(), removed),
    )


def plan_import(
    rt: Runtime,
    paths: list[str],
    recurse: bool = False,
    playlist: str | None = None,
    my_tags: list[str] | None = None,
    create_missing_in: str | None = None,
) -> Plan:
    """Add audio files or folders to the collection, optionally to a playlist (FR-44),
    tagging each new track with `my_tags` (FR-93)."""
    if not paths:
        raise PluginError(ErrorCode.INVALID_INPUT, "give at least one file or folder path")
    missing = [p for p in paths if not Path(p).expanduser().exists()]
    if missing:
        raise PluginError(ErrorCode.NOT_FOUND, "no such file or folder: " + ", ".join(missing[:5]))
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    name = None
    if playlist is not None:
        pl = resolve_playlist(playlist, idx.playlists, idx.paths)
        if pl.kind != "playlist":
            raise PluginError(ErrorCode.INVALID_INPUT, f"{idx.paths[pl.id]!r} is a {pl.kind}")
        name = pl.name  # rekordbox-edit looks playlists up by name
    full = [str(Path(p).expanduser()) for p in paths]
    ops, skipped = writes_rbe.plan_import(lib.db(), full, recurse, name)
    changes = [
        Change(
            track_id=op.id or None,
            label=f"{op.track.ArtistName or '?'} - {op.track.Title or op.track.FileNameL}",
            field="collection" if op.action == "create" else "playlist",
            after="imported" if op.action == "create" else f"add to {playlist}",
        )
        for op in ops
    ]
    warnings = ["Rekordbox analyses new tracks (BPM, key, waveform) the next time it opens."]
    if any(s.reason == "already_exists" for s in skipped):
        warnings.append("Some files are already in the collection and are skipped.")
    tag_names = list(dict.fromkeys(t.strip() for t in my_tags or [] if t.strip()))
    tags = None
    if tag_names:
        rows = my_tag_rows(lib.db())
        tags = resolve_adds(
            tag_names,
            [r for r in rows if not r.is_section],
            {r.id: r for r in rows if r.is_section},
            create_missing_in,
        )
        warnings += tags.warnings
        shown = ", ".join(n for _, n in tags.refs)
        changes = [
            c.model_copy(update={"after": f"imported, My Tags: {shown}"})
            if c.field == "collection"
            else c
            for c in changes
        ]
        warnings.append(
            f"New tracks get the My Tag(s) {shown}; tracks already in the collection don't."
        )

    def run(db: Any) -> Outcome:
        outcome, created = writes_rbe.apply_import(db, full, recurse, name, ops)
        if tags is not None and created:
            refs = [r for r, _ in tags.refs]
            writes_prb.apply_my_tags(
                db,
                dict.fromkeys(created, refs),
                {},
                tags.new_section,
                tags.new_tags,
                tags.section_id,
            )
            db.commit()
        return outcome

    return register_plan(
        rt,
        lib,
        state,
        kind="import",
        summary=f"Import {sum(op.action == 'create' for op in ops)} new track(s)"
        + (f" into {playlist!r}" if playlist else "")
        + (f", tagged {', '.join(n for _, n in tags.refs)}" if tags else ""),
        changes=changes,
        affected_count=len(ops),
        engine="rbe",
        run=run,
        skipped=skipped,
        warnings=warnings,
    )


def plan_convert(
    rt: Runtime,
    format_out: str,
    track_ids: list[str] | None = None,
    query: TrackQuery | None = None,
    delete_originals: str = "none",
) -> Plan:
    """Re-encode tracks (for example FLAC to AIFF), keeping cues and analysis (FR-45)."""
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    ids = resolve_track_ids(rt, track_ids, query)
    fmt = format_out.lower()
    ops, skipped = writes_rbe.plan_convert(lib.db(), ids, fmt, delete_originals)
    changes = [
        Change(
            track_id=op.id,
            label=label(idx.by_id.get(op.id), op.id),
            field="file",
            before=f"{op.source_file_type} {op.source_path}",
            after=f"{op.output_file_type} {op.output_path}",
        )
        for op in ops
    ]
    warnings = [
        "Each file is converted and saved on its own: if one fails, the ones before it "
        "stay converted.",
        "The new files are written next to the originals. Restoring the backup points the "
        "tracks back at the originals but leaves the new files on disk.",
    ]
    if fmt == "mp3":
        warnings.append("MP3 is lossy: some audio quality is lost.")
    if delete_originals != "none":
        warnings.append(
            "Original files will be deleted"
            + (" when the conversion is lossless" if delete_originals == "lossless" else "")
            + ". The backup does NOT keep audio files."
        )
    converted = [op.id for op in ops]
    return register_plan(
        rt,
        lib,
        state,
        kind="convert",
        summary=f"Convert {len(ops)} track(s) to {fmt.upper()}"
        + ("" if delete_originals == "none" else f", deleting originals ({delete_originals})"),
        changes=changes,
        affected_count=len(ops),
        engine="rbe",
        run=lambda db: writes_rbe.apply_convert(db, converted, fmt, delete_originals, ops),
        skipped=skipped,
        warnings=warnings,
        needs_file_delete_confirmation=delete_originals != "none",
        share_files=share_files(lib.db(), converted),
    )
