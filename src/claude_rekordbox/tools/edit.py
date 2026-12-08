"""`plan_track_edit` (spec §6.4, §8.2, FR-20 to FR-22, FR-24, D-07, D-09)."""

from __future__ import annotations

from typing import Any

from claude_rekordbox.config import ConfigState
from claude_rekordbox.core.keys import parse_key
from claude_rekordbox.core.track import IndexedTrack, normalise
from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library import writes_prb
from claude_rekordbox.library.index import LibraryIndex
from claude_rekordbox.library.reads import artist_state, colour_rows, key_rows
from claude_rekordbox.library.session import Library
from claude_rekordbox.library.writes_rbe import RBE_FIELDS, EditSpec, apply_edit, plan_edit
from claude_rekordbox.models.plan import Change, Plan, Skip
from claude_rekordbox.models.query import TrackQuery
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.safety.plans import Outcome
from claude_rekordbox.tools.safety import register_plan
from claude_rekordbox.tools.search import resolve_track_ids

#: Fields set through pyrekordbox directly (FR-22, FR-24, spec §6.4).
PRB_FIELDS = ("Colour", "Remixer", "OriginalArtist", "Key")
ALL_FIELDS = (*RBE_FIELDS, *PRB_FIELDS)
_ARTIST_COLUMN = {"Remixer": "RemixerID", "OriginalArtist": "OrgArtistID"}
_CLEAR = {"", "none"}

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


def _check_field(field: str) -> None:
    if field not in ALL_FIELDS:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"unknown field {field!r}; editable fields: {', '.join(ALL_FIELDS)}",
        )


def _spec(field: str, value: str | None, match: str | None, replace: str | None) -> EditSpec:
    """Validates value versus match + replace; for PRB fields the result only carries them."""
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


def _plan_prb(
    rt: Runtime,
    lib: Library,
    state: ConfigState,
    idx: LibraryIndex,
    field: str,
    spec: EditSpec,
    ids: list[str],
) -> Plan:
    db = lib.db()
    tracks = {t: idx.by_id[t] for t in ids}
    changes: list[Change] = []
    skipped: list[Skip] = []
    warnings: list[str] = []
    values: dict[str, str | None] = {}
    run: Any
    value = spec.replace_value

    if field in ("Colour", "Key"):
        if spec.match is not None:
            raise PluginError(ErrorCode.INVALID_INPUT, f"{field} takes a value, not match/replace")
        clear = normalise(value) in _CLEAR
        if field == "Colour":
            rows = {normalise(r.name): r for r in colour_rows(db)}
            row = None if clear else rows.get(normalise(value))
            if not clear and row is None:
                names = ", ".join(sorted(r.name for r in rows.values()))
                raise PluginError(
                    ErrorCode.INVALID_INPUT, f"unknown colour {value!r}; colours: {names}, or none"
                )
            target_id, shown = ("0", None) if row is None else (row.id, row.name)
            for tid, t in tracks.items():
                if t.colour == shown:
                    skipped.append(Skip(track_id=tid, reason="no_change"))
                else:
                    values[tid] = target_id
                    changes.append(
                        Change(
                            track_id=tid,
                            label=label(t, tid),
                            field=field,
                            before=t.colour,
                            after=shown,
                        )
                    )
        else:
            key = None if clear else parse_key(value)
            if not clear and key is None:
                raise PluginError(
                    ErrorCode.INVALID_INPUT,
                    f"unknown key {value!r}: use Camelot (8A) or classic (Am, F#m, Db)",
                )
            target: str | None = "0"
            if key is not None:
                same = [r for r in key_rows(db) if parse_key(r.name) == key]
                # Follow the library's own notation: the most-used row (spec §9.1).
                best = max(same, key=lambda r: (r.uses, r.id), default=None)
                target = best.id if best else None
            for tid, t in tracks.items():
                if target is None:
                    skipped.append(Skip(track_id=tid, reason="key_not_found"))
                elif t.key == key:
                    skipped.append(Skip(track_id=tid, reason="no_change"))
                else:
                    values[tid] = target
                    changes.append(
                        Change(
                            track_id=tid,
                            label=label(t, tid),
                            field=field,
                            before=t.key.camelot if t.key else None,
                            after=key.camelot if key else None,
                        )
                    )
            if target is None:
                warnings.append(
                    f"No key row in this library means {key}; Rekordbox creates key rows "
                    "when it analyses tracks, and the plugin never does."
                )
            warnings.append("Rekordbox may overwrite a hand-set key if the track is re-analysed.")
        column = "ColorID" if field == "Colour" else "KeyID"
        run = lambda db: Outcome(writes_prb.set_content_ids(db, column, values))  # noqa: E731
    else:
        attr = "remixer" if field == "Remixer" else "original_artist"
        new_names: set[str] = set()
        for tid, t in tracks.items():
            old = getattr(t, attr)
            new = old.replace(spec.match, value) if spec.match is not None else value
            new = new.strip()
            if new == old:
                skipped.append(Skip(track_id=tid, reason="no_change"))
                continue
            if new:
                live, only_dead = artist_state(db, new)
                if only_dead:
                    raise PluginError(
                        ErrorCode.INVALID_INPUT,
                        f"an artist named {new!r} was deleted in Rekordbox and can't be reused; "
                        "use a slightly different name",
                    )
                if not live:
                    new_names.add(new)
            values[tid] = new or None
            changes.append(
                Change(
                    track_id=tid,
                    label=label(t, tid),
                    field=field,
                    before=old or None,
                    after=new or None,
                )
            )
        if new_names:
            warnings.append("New artist record(s) will be created: " + ", ".join(sorted(new_names)))
        warnings.append(
            f"{field} is a shared artist record: tracks are pointed at the artist with that "
            "exact name; other tracks keep theirs, and artists left unused are not deleted."
        )
        column = _ARTIST_COLUMN[field]
        run = lambda db: Outcome(writes_prb.set_artists(db, column, values))  # noqa: E731

    if not changes:
        warnings.append("Nothing to change.")
    shown_value = "(cleared)" if normalise(value) in _CLEAR and spec.match is None else repr(value)
    summary = (
        f"Set {field} = {shown_value} on {len(changes)} track(s)"
        if spec.match is None
        else f"Replace {spec.match!r} with {value!r} in {field} on {len(changes)} track(s)"
    )
    return register_plan(
        rt,
        lib,
        state,
        kind="track_edit",
        summary=summary,
        changes=changes,
        affected_count=len(changes),
        engine="prb",
        run=run,
        skipped=skipped,
        warnings=warnings,
    )


def plan_track_edit(
    rt: Runtime,
    field: str,
    value: str | None = None,
    match: str | None = None,
    replace: str | None = None,
    track_ids: list[str] | None = None,
    query: TrackQuery | None = None,
) -> Plan:
    _check_field(field)
    spec = _spec(field, value, match, replace)
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    ids = resolve_track_ids(rt, track_ids, query)
    if field in PRB_FIELDS:
        return _plan_prb(rt, lib, state, idx, field, spec, ids)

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
