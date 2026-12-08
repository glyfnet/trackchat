"""`plan_playlist_change` (spec §8.3, FR-30 to FR-32, D-16).

Validation happens here, against the index, so errors come back at plan
time. The stored executor only replays IDs.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any

from trackchat.core import smart
from trackchat.core.filter import sort_tracks
from trackchat.core.keys import parse_key
from trackchat.core.playlists import descendants, resolve_playlist
from trackchat.core.track import PlaylistInfo, normalise
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import writes_prb
from trackchat.library.index import LibraryIndex
from trackchat.library.reads import (
    colour_rows,
    evaluate_smart,
    key_rows,
    my_tag_rows,
    smart_conditions,
)
from trackchat.library.session import Library
from trackchat.models.plan import Change, Plan, Skip
from trackchat.models.playlist import (
    AddTracks,
    CreateFolder,
    CreatePlaylist,
    CreateSmart,
    Delete,
    Duplicate,
    Merge,
    Move,
    PlaylistAction,
    RemoveTracks,
    Rename,
    Reorder,
    ReplaceTrack,
)
from trackchat.runtime import Runtime
from trackchat.safety.plans import Outcome
from trackchat.tools.edit import label
from trackchat.tools.safety import register_plan

Run = Callable[[Any], Outcome]


def _target(idx: LibraryIndex, ref: str, *kinds: str) -> PlaylistInfo:
    pl = resolve_playlist(ref, idx.playlists, idx.paths)
    if kinds and pl.kind not in kinds:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"{idx.paths[pl.id]!r} is a {pl.kind}; this action needs a {' or '.join(kinds)}",
        )
    return pl


def _folder(idx: LibraryIndex, path: str | None) -> PlaylistInfo | None:
    return None if path is None else _target(idx, path, "folder")


def _known(idx: LibraryIndex, ids: list[str]) -> None:
    unknown = [t for t in ids if t not in idx.by_id]
    if unknown:
        raise PluginError(ErrorCode.NOT_FOUND, "no tracks with IDs: " + ", ".join(unknown[:10]))


def _track_changes(idx: LibraryIndex, path: str, ids: list[str], verb: str) -> list[Change]:
    return [
        Change(
            track_id=t, label=label(idx.by_id.get(t), t), field="playlist", after=f"{verb} {path}"
        )
        for t in ids
    ]


Planned = tuple[str, list[Change], int, Run, list[Skip], list[str]]


def smart_lookups(lib: Library) -> smart.Lookups:
    db = lib.db()
    tags = [r for r in my_tag_rows(db) if not r.is_section]
    colours = colour_rows(db)
    keys = key_rows(db)

    def spelling(value: str) -> str | None:
        key = parse_key(value)
        same = [r for r in keys if key is not None and parse_key(r.name) == key]
        best = max(same, key=lambda r: (r.uses, r.id), default=None)
        return best.name if best else None

    return smart.Lookups(
        my_tag_ids={normalise(r.name): r.id for r in tags},
        my_tag_names={r.id: r.name for r in tags},
        colour_ids={normalise(r.name): r.id for r in colours},
        colour_names={r.id: r.name for r in colours},
        key_spelling=spelling,
    )


def _text(c: dict[str, str]) -> str:
    out = f"{c['property']} {c['operator']} {c['value']}"
    if "value2" in c:
        out += f" to {c['value2']}"
    if "unit" in c:
        out += f" {c['unit']}(s)"
    return out


def _where(idx: LibraryIndex, parent: PlaylistInfo | None, name: str) -> tuple[str, list[str]]:
    """The new item's path, and a warning if its folder already has that name."""
    siblings = idx.children.get(parent.id if parent else "root", [])
    path = f"{idx.paths[parent.id]}/{name}" if parent else name
    dup = any(idx.playlists[s].name == name for s in siblings)
    where = idx.paths[parent.id] if parent else "the top level"
    return path, [f"{where} already has an item named {name!r}."] if dup else []


def _members_in_order(lib: Library, idx: LibraryIndex, pl: PlaylistInfo) -> list[str]:
    if pl.kind == "playlist":
        return list(idx.playlist_tracks.get(pl.id, []))
    logical, raws = smart_conditions(lib.db(), pl.id)
    hits = [idx.by_id[t] for t in evaluate_smart(lib.db(), logical, raws) if t in idx.by_id]
    return [t.id for t in sort_tracks(hits, [])]


def _plan_more(action: PlaylistAction, idx: LibraryIndex, lib: Library) -> Planned | None:
    """create_smart, duplicate and merge (FR-33, FR-35); None for the other actions."""
    if isinstance(action, CreateSmart):
        parent = _folder(idx, action.parent_path)
        path, warnings = _where(idx, parent, action.name)
        lk = smart_lookups(lib)
        raws = [
            smart.to_raw(
                c.property,
                c.operator,
                str(c.value),
                None if c.value2 is None else str(c.value2),
                c.unit,
                lk,
                normalise,
            )
            for c in action.conditions
        ]
        logical = smart.LOGICAL_ALL if action.match == "all" else smart.LOGICAL_ANY
        matches = sum(t in idx.by_id for t in evaluate_smart(lib.db(), logical, raws))
        if any(r.unit == "day" for r in raws):
            warnings.append(
                "Rekordbox is only confirmed to write 'in the last' in months; check the "
                "playlist in Rekordbox after applying."
            )
        changes = [
            Change(
                label=path, field="smart playlist", after=f"created, matches {matches} tracks now"
            )
        ]
        changes += [
            Change(label=path, field="condition", after=_text(smart.describe(r, lk))) for r in raws
        ]
        parent_id = parent.id if parent else None
        return (
            f"Create smart playlist {path!r} ({action.match} of {len(raws)} condition(s)), "
            f"matching {matches} track(s) now",
            changes,
            1,
            lambda db: Outcome(writes_prb.create_smart(db, action.name, parent_id, logical, raws)),
            [],
            warnings,
        )

    if isinstance(action, Duplicate):
        src = _target(idx, action.playlist, "playlist", "smart")
        if action.parent_path is not None:
            parent = _folder(idx, action.parent_path)
        else:
            parent = idx.playlists.get(src.parent_id)
        parent_id = parent.id if parent else None
        path, warnings = _where(idx, parent, action.new_name)
        if src.kind == "smart":
            logical, raws = smart_conditions(lib.db(), src.id)
            return (
                f"Duplicate smart playlist {idx.paths[src.id]!r} as {path!r}",
                [Change(label=path, field="smart playlist", after=f"copy of {idx.paths[src.id]}")],
                1,
                lambda db: Outcome(
                    writes_prb.create_smart(db, action.new_name, parent_id, logical, raws)
                ),
                [],
                warnings,
            )
        ids = _members_in_order(lib, idx, src)
        changes = [Change(label=path, field="playlist", after=f"copy of {idx.paths[src.id]}")]
        changes += _track_changes(idx, path, ids, "add to")
        return (
            f"Duplicate {idx.paths[src.id]!r} as {path!r} with {len(ids)} track(s)",
            changes,
            len(ids),
            lambda db: Outcome(writes_prb.create_playlist(db, action.new_name, parent_id, ids)),
            [],
            warnings,
        )

    if isinstance(action, ReplaceTrack):
        return _plan_replace(action, idx)

    if isinstance(action, Merge):
        sources = [_target(idx, ref, "playlist", "smart") for ref in action.sources]
        if len({s.id for s in sources}) < len(sources):
            raise PluginError(ErrorCode.INVALID_INPUT, "a playlist is listed twice in sources")
        parent = _folder(idx, action.parent_path)
        parent_id = parent.id if parent else None
        path, warnings = _where(idx, parent, action.target_name)
        seen: dict[str, None] = {}
        total = 0
        for src in sources:
            members = _members_in_order(lib, idx, src)
            total += len(members)
            seen.update(dict.fromkeys(members))
        ids = list(seen)
        if any(s.kind == "smart" for s in sources):
            warnings.append(
                "Smart playlist members are added as they match now, sorted by artist and title; "
                "the new playlist is a normal one and won't update."
            )
        warnings.append("The source playlists are left as they are.")
        changes = [Change(label=path, field="playlist", after="created")]
        changes += _track_changes(idx, path, ids, "add to")
        return (
            f"Merge {len(sources)} playlists into {path!r}: {len(ids)} track(s) "
            f"({total - len(ids)} duplicate(s) left out)",
            changes,
            len(ids),
            lambda db: Outcome(writes_prb.create_playlist(db, action.target_name, parent_id, ids)),
            [],
            warnings,
        )
    return None


def _plan_replace(action: ReplaceTrack, idx: LibraryIndex) -> Planned:
    old, new = action.track_id, action.with_track_id
    _known(idx, [old, new])
    if old == new:
        raise PluginError(ErrorCode.INVALID_INPUT, "track_id and with_track_id are the same")
    holding = [p for p, ids in idx.playlist_tracks.items() if old in ids]
    if action.playlists:
        wanted = [_target(idx, ref, "playlist").id for ref in action.playlists]
        not_in = [idx.paths[p] for p in wanted if p not in holding]
        if not_in:
            raise PluginError(
                ErrorCode.INVALID_INPUT, f"track {old} is not in: " + ", ".join(not_in[:10])
            )
        holding = list(dict.fromkeys(wanted))
    if not holding:
        raise PluginError(ErrorCode.INVALID_INPUT, f"track {old} is in no playlist")
    holding.sort(key=lambda p: idx.paths[p])
    changes: list[Change] = []
    warnings = [
        "Rating, My Tags, cues and play count stay with the old copy; "
        "the old copy stays in the collection."
    ]
    for pid in holding:
        path = idx.paths[pid]
        ids = idx.playlist_tracks[pid]
        pos = ids.index(old) + 1
        if new in ids:
            after = f"remove from {path} (the new copy is already there)"
        else:
            after = f"replace in {path} at position {pos}"
        changes.append(
            Change(track_id=old, label=label(idx.by_id[old], old), field="playlist", after=after)
        )
        if ids.count(old) > 1:
            warnings.append(f"{path} has the old copy {ids.count(old)} times; it is put in once.")
    return (
        f"Swap {label(idx.by_id[old], old)!r} for track {new} in {len(holding)} playlist(s)",
        changes,
        len(holding),
        lambda db: Outcome(writes_prb.replace_track(db, holding, old, new)),
        [],
        warnings,
    )


def _plan(action: PlaylistAction, idx: LibraryIndex) -> Planned:
    """Returns summary, changes, affected count, executor, skips, warnings."""
    skips: list[Skip] = []
    warnings: list[str] = []

    if isinstance(action, CreatePlaylist | CreateFolder):
        parent = _folder(idx, action.parent_path)
        parent_id = parent.id if parent else None
        where = idx.paths[parent.id] if parent else "the top level"
        siblings = idx.children.get(parent_id or "root", [])
        if any(idx.playlists[s].name == action.name for s in siblings):
            warnings.append(f"{where} already has an item named {action.name!r}.")
        path = f"{idx.paths[parent.id]}/{action.name}" if parent else action.name
        if isinstance(action, CreateFolder):
            changes = [Change(label=path, field="folder", after="created")]
            return (
                f"Create folder {path!r}",
                changes,
                1,
                lambda db: Outcome(writes_prb.create_folder(db, action.name, parent_id)),
                skips,
                warnings,
            )
        ids = list(action.track_ids)
        _known(idx, ids)
        changes = [Change(label=path, field="playlist", after="created")]
        changes += _track_changes(idx, path, ids, "add to")
        return (
            f"Create playlist {path!r} with {len(ids)} track(s)",
            changes,
            len(ids),
            lambda db: Outcome(writes_prb.create_playlist(db, action.name, parent_id, ids)),
            skips,
            warnings,
        )

    if isinstance(action, AddTracks):
        pl = _target(idx, action.playlist, "playlist")
        path = idx.paths[pl.id]
        _known(idx, action.track_ids)
        current = idx.playlist_tracks.get(pl.id, [])
        if action.position is not None and action.position > len(current) + 1:
            raise PluginError(
                ErrorCode.INVALID_INPUT, f"position is past the end ({len(current)} tracks)"
            )
        present = set(current)
        ids = []
        for t in dict.fromkeys(action.track_ids):
            if t in present:
                skips.append(Skip(track_id=t, reason="already_in_playlist"))
            else:
                ids.append(t)
        where = "at the end" if action.position is None else f"at position {action.position}"
        add_ids = list(ids)
        return (
            f"Add {len(ids)} track(s) to {path!r} {where}",
            _track_changes(idx, path, ids, "add to"),
            len(ids),
            lambda db: Outcome(writes_prb.add_tracks(db, pl.id, add_ids, action.position)),
            skips,
            warnings,
        )

    if isinstance(action, RemoveTracks):
        pl = _target(idx, action.playlist, "playlist")
        path = idx.paths[pl.id]
        present = set(idx.playlist_tracks.get(pl.id, []))
        ids = []
        for t in dict.fromkeys(action.track_ids):
            if t in present:
                ids.append(t)
            else:
                skips.append(Skip(track_id=t, reason="not_in_playlist"))
        rm_ids = list(ids)
        return (
            f"Remove {len(ids)} track(s) from {path!r} (the tracks stay in the collection)",
            _track_changes(idx, path, ids, "remove from"),
            len(ids),
            lambda db: Outcome(writes_prb.remove_tracks(db, pl.id, rm_ids)),
            skips,
            warnings,
        )

    if isinstance(action, Reorder):
        pl = _target(idx, action.playlist, "playlist")
        path = idx.paths[pl.id]
        current = idx.playlist_tracks.get(pl.id, [])
        if Counter(current) != Counter(action.ordered_track_ids):
            raise PluginError(
                ErrorCode.INVALID_INPUT,
                f"ordered_track_ids must list exactly the {len(current)} tracks now in {path!r}, "
                "each once (get_playlist_tracks shows them)",
            )
        new = list(action.ordered_track_ids)
        changes = [
            Change(
                track_id=t,
                label=label(idx.by_id.get(t), t),
                field="position",
                before=old + 1,
                after=i + 1,
            )
            for i, t in enumerate(new)
            if (old := current.index(t)) != i
        ]
        return (
            f"Reorder {path!r}: {len(changes)} of {len(new)} track(s) move",
            changes,
            len(changes),
            lambda db: Outcome(writes_prb.reorder(db, pl.id, new)),
            skips,
            warnings,
        )

    if isinstance(action, Rename):
        pl = _target(idx, action.playlist)
        path = idx.paths[pl.id]
        return (
            f"Rename {path!r} to {action.new_name!r}",
            [Change(label=path, field="name", before=pl.name, after=action.new_name)],
            1,
            lambda db: Outcome(writes_prb.rename(db, pl.id, action.new_name)),
            skips,
            warnings,
        )

    if isinstance(action, Move):
        pl = _target(idx, action.playlist)
        path = idx.paths[pl.id]
        parent = _folder(idx, action.new_parent_path)
        if parent is None and action.position is None:
            raise PluginError(ErrorCode.INVALID_INPUT, "give new_parent_path, position, or both")
        if parent is not None and (
            parent.id == pl.id or parent.id in descendants(pl.id, idx.children)
        ):
            raise PluginError(ErrorCode.INVALID_INPUT, "a folder cannot move inside itself")
        dest_id = parent.id if parent else pl.parent_id
        n = len(idx.children.get(dest_id, [])) + (0 if dest_id == pl.parent_id else 1)
        if action.position is not None and action.position > n:
            raise PluginError(ErrorCode.INVALID_INPUT, f"position is past the end ({n} items)")
        dest = idx.paths[parent.id] if parent else "its folder"
        where = f"position {action.position} in {dest}" if action.position else f"the end of {dest}"
        parent_id = parent.id if parent else None
        return (
            f"Move {path!r} to {where}",
            [
                Change(
                    label=path,
                    field="location",
                    before=idx.paths.get(pl.parent_id, "top level"),
                    after=where,
                )
            ],
            1,
            lambda db: Outcome(writes_prb.move(db, pl.id, parent_id, action.position)),
            skips,
            warnings,
        )

    assert isinstance(action, Delete)
    pl = _target(idx, action.playlist)
    path = idx.paths[pl.id]
    below = descendants(pl.id, idx.children) if pl.kind == "folder" else []
    if below and not action.recursive:
        raise PluginError(
            ErrorCode.CONFIRMATION_REQUIRED,
            f"{path!r} holds {len(below)} playlist(s) and folder(s); they would all be deleted. "
            "Show the user, then plan again with recursive=true",
        )
    changes = [Change(label=path, field=pl.kind, after="deleted")]
    for d in below:
        count = len(idx.playlist_tracks.get(d, []))
        changes.append(
            Change(
                label=idx.paths[d],
                field=idx.playlists[d].kind,
                before=f"{count} tracks",
                after="deleted",
            )
        )
    warnings.append("The tracks themselves stay in the collection.")
    return (
        f"Delete {pl.kind} {path!r}" + (f" and {len(below)} item(s) inside it" if below else ""),
        changes,
        1 + len(below),
        lambda db: Outcome(writes_prb.delete(db, pl.id)),
        skips,
        warnings,
    )


def plan_playlist_change(rt: Runtime, action: PlaylistAction) -> Plan:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    planned = _plan_more(action, idx, lib) or _plan(action, idx)
    summary, changes, affected, run, skips, warnings = planned
    return register_plan(
        rt,
        lib,
        state,
        kind="playlist",
        summary=summary,
        changes=changes,
        affected_count=affected,
        engine="prb",
        run=run,
        skipped=skips,
        warnings=warnings,
    )
