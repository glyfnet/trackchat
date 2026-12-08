"""`plan_playlist_change` (spec §8.3, FR-30 to FR-32, D-16).

Validation happens here, against the index, so errors come back at plan
time. The stored executor only replays IDs.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any

from claude_rekordbox.core.playlists import descendants, resolve_playlist
from claude_rekordbox.core.track import PlaylistInfo
from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library import writes_prb
from claude_rekordbox.library.index import LibraryIndex
from claude_rekordbox.models.plan import Change, Plan, Skip
from claude_rekordbox.models.playlist import (
    AddTracks,
    CreateFolder,
    CreatePlaylist,
    Delete,
    Move,
    PlaylistAction,
    RemoveTracks,
    Rename,
    Reorder,
)
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.safety.plans import Outcome
from claude_rekordbox.tools.edit import label
from claude_rekordbox.tools.safety import register_plan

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


def _plan(
    action: PlaylistAction, idx: LibraryIndex
) -> tuple[str, list[Change], int, Run, list[Skip], list[str]]:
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
    summary, changes, affected, run, skips, warnings = _plan(action, idx)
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
