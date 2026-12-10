"""Writes through rekordbox-edit: edit, relink, remove, import (spec §8.2, D-07, D-09).

Planning calls `edit(..., dry_run=True)` on the read handle; a dry run
reaches neither RBE's running check nor its lock (survey). Applying
replays the planned ops on the write handle with `edit(..., ops=...)`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from pyrekordbox import Rekordbox6Database
from rekordbox_edit.api import convert, edit, import_tracks, remove
from rekordbox_edit.errors import DependencyMissingError, DirectoryConfirmationRequired, InputError
from rekordbox_edit.models import (
    ConvertOp,
    ConvertRequest,
    EditOp,
    EditRequest,
    ImportOp,
    ImportRequest,
    RemoveOp,
    RemoveRequest,
)

from trackchat.errors import ErrorCode, PluginError
from trackchat.models.plan import Skip
from trackchat.safety.plans import Outcome

#: Fields RBE edits, as plan_track_edit names them (FR-20).
RBE_FIELDS = (
    "Title",
    "Comment",
    "ArtistName",
    "AlbumName",
    "ComposerName",
    "Genre",
    "Label",
    "ISRC",
    "TrackNo",
    "DiscNo",
    "ReleaseYear",
    "Rating",
)


@dataclass(frozen=True)
class EditSpec:
    field: str
    replace_value: str
    match: str | None = None
    allow_missing: bool = False  # FolderPath only
    allow_mismatch: bool = False  # FolderPath only

    def request(self, track_ids: list[str]) -> EditRequest:
        try:
            return EditRequest(
                track_ids=track_ids,
                field=self.field,
                replace_value=self.replace_value,
                match_pattern=self.match,
                allow_missing=self.allow_missing,
                allow_mismatch=self.allow_mismatch,
            )
        except ValidationError as exc:
            raise PluginError(ErrorCode.INVALID_INPUT, str(exc)) from exc


def _skips(result: Any) -> list[Skip]:
    return [
        Skip(track_id=str(s.track.ID) if s.track else None, reason=str(s.reason))
        for s in result.skipped
    ]


def _dry(run: Any) -> Any:
    """Run an RBE dry run, translating its expected errors."""
    try:
        return run()
    except DirectoryConfirmationRequired as exc:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"{exc.directories} folder(s) with {exc.files} file(s) would be imported; "
            "confirm with the user, then plan again with recurse=true",
        ) from exc
    except InputError as exc:
        raise PluginError(ErrorCode.INVALID_INPUT, str(exc)) from exc
    except DependencyMissingError as exc:
        raise PluginError(ErrorCode.FFMPEG_MISSING, str(exc)) from exc


def plan_edit(
    db: Rekordbox6Database, track_ids: list[str], spec: EditSpec
) -> tuple[list[EditOp], list[Skip]]:
    result = _dry(lambda: edit(db, spec.request(track_ids), dry_run=True).result)
    return list(result.edits), _skips(result)


def apply_edit(
    db: Rekordbox6Database, track_ids: list[str], spec: EditSpec, ops: list[EditOp]
) -> Outcome:
    result = edit(db, spec.request(track_ids), ops=ops).result
    return Outcome(applied=len(result.edits), skipped=_skips(result))


def plan_remove(
    db: Rekordbox6Database, track_ids: list[str], delete_files: bool
) -> tuple[list[RemoveOp], list[Skip]]:
    req = RemoveRequest(track_ids=track_ids, delete_source=delete_files)
    result = _dry(lambda: remove(db, req, dry_run=True).result)
    return list(result.removed), _skips(result)


def apply_remove(
    db: Rekordbox6Database, track_ids: list[str], delete_files: bool, ops: list[RemoveOp]
) -> Outcome:
    req = RemoveRequest(track_ids=track_ids, delete_source=delete_files)
    result = remove(db, req, ops=ops).result
    return Outcome(applied=len(result.removed), skipped=_skips(result))


def remove_now(db: Rekordbox6Database, track_ids: list[str]) -> Outcome:
    """Remove tracks, planned afresh: used after a merge has already changed the
    tracks' playlists and history in the same apply. Files stay on disk."""
    result = remove(db, RemoveRequest(track_ids=track_ids, delete_source=False)).result
    return Outcome(applied=len(result.removed), skipped=_skips(result))


def _import_request(paths: list[str], recurse: bool, playlist: str | None) -> ImportRequest:
    return ImportRequest(paths=paths, recurse=recurse, playlist=playlist)


def plan_import(
    db: Rekordbox6Database, paths: list[str], recurse: bool, playlist: str | None
) -> tuple[list[ImportOp], list[Skip]]:
    req = _import_request(paths, recurse, playlist)
    result = _dry(lambda: import_tracks(db, req, dry_run=True).result)
    return list(result.added), _skips(result)


def apply_import(
    db: Rekordbox6Database,
    paths: list[str],
    recurse: bool,
    playlist: str | None,
    ops: list[ImportOp],
) -> tuple[Outcome, list[str]]:
    """Import, committed by RBE (D-09). Also returns the IDs of the rows created."""
    result = import_tracks(db, _import_request(paths, recurse, playlist), ops=ops).result
    created = [op.id for op in result.added if op.action == "create" and op.id]
    return Outcome(applied=len(result.added), skipped=_skips(result)), created


def _convert_request(ids: list[str], format_out: str, delete_originals: str) -> ConvertRequest:
    try:
        return ConvertRequest(
            track_ids=ids, format_out=format_out, delete_originals=delete_originals
        )
    except ValidationError as exc:
        raise PluginError(ErrorCode.INVALID_INPUT, str(exc)) from exc


def plan_convert(
    db: Rekordbox6Database, track_ids: list[str], format_out: str, delete_originals: str
) -> tuple[list[ConvertOp], list[Skip]]:
    """Dry run: needs FFmpeg on PATH (RBE checks first), but encodes nothing."""
    req = _convert_request(track_ids, format_out, delete_originals)
    result = _dry(lambda: convert(db, req, dry_run=True).result)
    return list(result.converted), _skips(result)


def apply_convert(
    db: Rekordbox6Database,
    track_ids: list[str],
    format_out: str,
    delete_originals: str,
    ops: list[ConvertOp],
) -> Outcome:
    req = _convert_request(track_ids, format_out, delete_originals)
    result = convert(db, req, ops=ops).result
    return Outcome(applied=len(result.converted), skipped=_skips(result))
