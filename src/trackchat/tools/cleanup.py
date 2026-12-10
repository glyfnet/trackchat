"""`plan_remove_duplicate_cues` and `plan_merge_duplicates` (spec §8.2, §9.15, §9.16,
FR-95, FR-97)."""

from __future__ import annotations

from typing import Any

from trackchat.core import cues as core_cues
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import reads, writes_prb, writes_rbe
from trackchat.library.reads import my_tag_rows, share_files, song_tags
from trackchat.models.plan import Change, Plan
from trackchat.models.query import TrackQuery
from trackchat.runtime import Runtime
from trackchat.safety.plans import Outcome
from trackchat.tools.edit import label
from trackchat.tools.health import find_cue_duplicates
from trackchat.tools.safety import register_plan
from trackchat.tools.search import resolve_track_ids

MAX_COPIES = 20


def plan_remove_duplicate_cues(
    rt: Runtime,
    track_ids: list[str] | None = None,
    query: TrackQuery | None = None,
    tolerance_ms: int = core_cues.DEFAULT_TOLERANCE_MS,
    include_memory_at_hot_cues: bool = False,
) -> Plan:
    """Remove cues that repeat another cue of the same type (FR-95)."""
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    if track_ids is None and query is None:
        ids = [t.id for t in idx.tracks]
    else:
        ids = resolve_track_ids(rt, track_ids, query)
    tracks = [idx.by_id[t] for t in ids]
    found = find_cue_duplicates(lib, tracks, tolerance_ms, include_memory_at_hot_cues)
    remove = {t.id: [d.remove.id for d in dups] for t, dups in found}
    changes = [
        Change(
            track_id=t.id,
            label=label(t, t.id),
            field="cues",
            before=[f"{d.remove.label} at {core_cues.position(d.remove.in_ms)}" for d in dups],
            after=[f"kept: {d.keep.label}" for d in dups],
        )
        for t, dups in found
    ]
    n_cues = sum(len(v) for v in remove.values())
    warnings = [
        "Each removed cue repeats a kept cue at the same position. Its comment and colour "
        "go with it; the kept cue's stay.",
        "Rekordbox writes the new cue list to a USB stick at its next export or sync.",
    ]
    if any(d.remove.comment and d.remove.comment != d.keep.comment for _, ds in found for d in ds):
        warnings.append("Some removed cues have a comment the kept cue doesn't: see before.")
    if not changes:
        warnings.append("No duplicate cues found.")
    return register_plan(
        rt,
        lib,
        state,
        kind="cues",
        summary=f"Remove {n_cues} duplicate cue(s) from {len(changes)} track(s)",
        changes=changes,
        affected_count=len(changes),
        engine="prb",
        run=lambda db: Outcome(writes_prb.remove_cues(db, remove)),
        warnings=warnings,
    )


def plan_merge_duplicates(rt: Runtime, keep_track_id: str, remove_track_ids: list[str]) -> Plan:
    """Merge copies of a track into the one to keep, then remove the copies (FR-97)."""
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    copies = list(dict.fromkeys(remove_track_ids))
    if not copies:
        raise PluginError(ErrorCode.INVALID_INPUT, "give at least one copy to remove")
    if len(copies) > MAX_COPIES:
        raise PluginError(ErrorCode.INVALID_INPUT, f"at most {MAX_COPIES} copies per merge")
    if keep_track_id in copies:
        raise PluginError(ErrorCode.INVALID_INPUT, "the track to keep can't also be removed")
    unknown = [t for t in [keep_track_id, *copies] if t not in idx.by_id]
    if unknown:
        raise PluginError(ErrorCode.NOT_FOUND, "no tracks with IDs: " + ", ".join(unknown))
    keep = idx.by_id[keep_track_id]
    others = [idx.by_id[c] for c in copies]
    db = lib.db()

    playlists = sorted(
        {p for t in others for p in t.playlist_ids if idx.playlists[p].kind == "playlist"}
        if others
        else set()
    )
    tags_now = song_tags(db, [keep.id, *copies])
    names = {r.id: r.name for r in my_tag_rows(db)}
    new_tags = sorted(
        set().union(*(tags_now.get(c, set()) for c in copies)) - tags_now.get(keep.id, set())
    )
    rating = max(t.rating for t in [keep, *others])
    plays = sum(t.play_count for t in [keep, *others])
    history = reads.history_entries(db, copies)
    _, skipped = writes_rbe.plan_remove(db, copies, False)
    if skipped:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            "these copies can't be removed: "
            + ", ".join(f"{s.track_id} ({s.reason})" for s in skipped),
        )

    kl = label(keep, keep.id)
    changes = []
    in_playlists = [idx.paths[p] for p in playlists]
    if in_playlists:
        changes.append(Change(track_id=keep.id, label=kl, field="playlists", after=in_playlists))
    if new_tags:
        changes.append(
            Change(
                track_id=keep.id,
                label=kl,
                field="My Tags",
                before=sorted(names.get(t, t) for t in tags_now.get(keep.id, set())),
                after=sorted(names.get(t, t) for t in tags_now.get(keep.id, set()) | set(new_tags)),
            )
        )
    if rating != keep.rating:
        changes.append(
            Change(track_id=keep.id, label=kl, field="Rating", before=keep.rating, after=rating)
        )
    if plays != keep.play_count:
        changes.append(
            Change(
                track_id=keep.id, label=kl, field="Play count", before=keep.play_count, after=plays
            )
        )
    if history:
        changes.append(
            Change(track_id=keep.id, label=kl, field="history", after=f"+{history} play(s)")
        )
    for t in others:
        changes.append(
            Change(
                track_id=t.id,
                label=label(t, t.id),
                field="collection",
                before=f"{t.format}, {t.bitrate or '?'} kbps, {t.path}",
                after="removed (file stays on disk)",
            )
        )
    cue_n = reads.cue_counts(db, [keep.id, *copies])
    warnings = [
        f"Keeps {kl} ({keep.format}, {keep.bitrate or '?'} kbps). The copies' cues, beat grids "
        "and analysis are not carried over and are removed with them (the backup keeps them).",
        "Smart playlists update by themselves. Audio files stay on disk.",
    ]
    if cue_n.get(keep.id, 0) == 0 and any(cue_n.get(c, 0) for c in copies):
        warnings.append("The copy you keep has no cues, but a copy being removed has some.")

    def run(wdb: Any) -> Outcome:
        try:
            writes_prb.merge_into(
                wdb,
                keep.id,
                copies,
                playlists,
                new_tags,
                rating if rating != keep.rating else None,
                plays if plays != keep.play_count else None,
            )
            wdb.commit()
        except BaseException:
            wdb.rollback()
            raise
        return writes_rbe.remove_now(wdb, copies)

    return register_plan(
        rt,
        lib,
        state,
        kind="merge",
        summary=f"Merge {len(copies)} copy(ies) into {kl} and remove them",
        changes=changes,
        affected_count=1 + len(copies),
        engine="rbe",
        run=run,
        warnings=warnings,
        share_files=share_files(db, copies),
    )
