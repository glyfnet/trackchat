"""`plan_track_edit` (spec §8.2, FR-20, FR-21, D-07, D-09)."""

from __future__ import annotations

from claude_rekordbox.core.track import IndexedTrack
from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library.writes_rbe import RBE_FIELDS, EditSpec, apply_edit, plan_edit
from claude_rekordbox.models.plan import Change, Plan
from claude_rekordbox.models.query import TrackQuery
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.tools.safety import register_plan
from claude_rekordbox.tools.search import resolve_track_ids

#: Fields set through pyrekordbox directly; they arrive in T12 (FR-22, FR-24).
PRB_FIELDS = ("Colour", "Remixer", "OriginalArtist", "Key")

#: plan_track_edit field -> IndexedTrack attribute, for the "before" column.
_INDEX_ATTR = {
    "Title": "title",
    "Comment": "comment",
    "ArtistName": "artist",
    "AlbumName": "album",
    "ComposerName": "composer",
    "Genre": "genre",
    "Label": "label",
    "ISRC": "isrc",
    "TrackNo": "track_no",
    "DiscNo": "disc_no",
    "ReleaseYear": "release_year",
    "Rating": "rating",
}


def label(t: IndexedTrack | None, track_id: str) -> str:
    if t is None:
        return track_id
    return f"{t.artist or '?'} - {t.title or '?'}"


def _spec(field: str, value: str | None, match: str | None, replace: str | None) -> EditSpec:
    if field in PRB_FIELDS:
        raise PluginError(ErrorCode.INVALID_INPUT, f"editing {field} is not supported yet")
    if field not in RBE_FIELDS:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"unknown field {field!r}; editable fields: {', '.join(RBE_FIELDS)}",
        )
    if match is not None:
        if value is not None or replace is None:
            raise PluginError(
                ErrorCode.INVALID_INPUT, "give either value, or match together with replace"
            )
        if match == "":
            raise PluginError(ErrorCode.INVALID_INPUT, "match must not be empty")
        return EditSpec(field, replace, match)
    if value is None or replace is not None:
        raise PluginError(
            ErrorCode.INVALID_INPUT, "give either value, or match together with replace"
        )
    if field == "Rating" and value not in {"0", "1", "2", "3", "4", "5"}:
        raise PluginError(ErrorCode.INVALID_INPUT, "Rating is a whole number of stars, 0 to 5")
    return EditSpec(field, value)


def plan_track_edit(
    rt: Runtime,
    field: str,
    value: str | None = None,
    match: str | None = None,
    replace: str | None = None,
    track_ids: list[str] | None = None,
    query: TrackQuery | None = None,
) -> Plan:
    spec = _spec(field, value, match, replace)
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    ids = resolve_track_ids(rt, track_ids, query)

    ops, skipped = plan_edit(lib.db(), ids, spec)
    attr = _INDEX_ATTR[field]
    changes = [
        Change(
            track_id=op.id,
            label=label(idx.by_id.get(op.id), op.id),
            field=field,
            before=getattr(idx.by_id[op.id], attr) if op.id in idx.by_id else None,
            after=op.new_value,
        )
        for op in ops
    ]
    if spec.match is None:
        summary = f"Set {field} = {spec.replace_value!r} on {len(ops)} track(s)"
    else:
        summary = (
            f"Replace {spec.match!r} with {spec.replace_value!r} in {field} on {len(ops)} track(s)"
        )
    warnings: list[str] = []
    if field in ("ArtistName", "AlbumName", "ComposerName", "Genre", "Label"):
        warnings.append(
            f"{field} is a shared record: a new one is created if no {field} has that exact "
            "name; other tracks keep theirs."
        )
    if not ops:
        warnings.append("Nothing to change: every track already has that value.")
    return register_plan(
        rt,
        lib,
        state,
        kind="track_edit",
        summary=summary,
        changes=changes,
        affected_count=len(ops),
        engine="rbe",
        run=lambda db: apply_edit(db, ids, spec, ops),
        skipped=skipped,
        warnings=warnings,
    )
