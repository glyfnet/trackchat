"""Track edits through rekordbox-edit (spec §8.2, D-07, D-09).

Planning calls `edit(..., dry_run=True)` on the read handle; a dry run
reaches neither RBE's running check nor its lock (survey). Applying
replays the planned ops on the write handle with `edit(..., ops=...)`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from pyrekordbox import Rekordbox6Database
from rekordbox_edit.api import edit
from rekordbox_edit.errors import InputError
from rekordbox_edit.models import EditOp, EditRequest

from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.models.plan import Skip
from claude_rekordbox.safety.plans import Outcome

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

    def request(self, track_ids: list[str]) -> EditRequest:
        try:
            return EditRequest(
                track_ids=track_ids,
                field=self.field,
                replace_value=self.replace_value,
                match_pattern=self.match,
            )
        except ValidationError as exc:
            raise PluginError(ErrorCode.INVALID_INPUT, str(exc)) from exc


def _skips(result: Any) -> list[Skip]:
    return [
        Skip(track_id=str(s.track.ID) if s.track else None, reason=str(s.reason))
        for s in result.skipped
    ]


def plan_edit(
    db: Rekordbox6Database, track_ids: list[str], spec: EditSpec
) -> tuple[list[EditOp], list[Skip]]:
    try:
        result = edit(db, spec.request(track_ids), dry_run=True).result
    except InputError as exc:
        raise PluginError(ErrorCode.INVALID_INPUT, str(exc)) from exc
    return list(result.edits), _skips(result)


def apply_edit(
    db: Rekordbox6Database, track_ids: list[str], spec: EditSpec, ops: list[EditOp]
) -> Outcome:
    result = edit(db, spec.request(track_ids), ops=ops).result
    return Outcome(applied=len(result.edits), skipped=_skips(result))
