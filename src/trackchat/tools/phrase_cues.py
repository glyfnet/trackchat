"""`get_phrases`, `plan_phrase_cues`, `plan_remove_cues` (spec §8.7, §9.18,
FR-103 to FR-106, D-35, D-36).

The phrases come from Rekordbox's own analysis files, which TrackChat only
reads. Cues are added to the database as memory cues, hot cues or both,
coloured by the maintainer's scheme, like Rekordbox adds them; nothing on
disk changes. Hot cues already on a pad are replaced only on tracks the user
names after seeing them (D-36).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from trackchat.core import cues as core_cues
from trackchat.core import phrase_cues
from trackchat.core.phrase_cues import PAD_LETTERS, NewCue, PhraseMark
from trackchat.core.track import IndexedTrack
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import anlz, writes_prb
from trackchat.library.reads import analysis_paths, cue_rows
from trackchat.library.session import Library
from trackchat.models.phrases import CueInfo, PhraseInfo, TrackPhrases
from trackchat.models.plan import Change, Plan, Skip
from trackchat.models.query import TrackQuery
from trackchat.progress import step
from trackchat.runtime import Runtime
from trackchat.safety.plans import Outcome
from trackchat.tools.edit import label
from trackchat.tools.safety import register_plan
from trackchat.tools.search import resolve_track_ids, summary

MAX_BARS_LEFT = 128


def _analysis(lib: Library, tid: str) -> anlz.Analysis | None:
    path = analysis_paths(lib.db(), [tid]).get(tid)
    if path is None:
        return None
    try:
        return anlz.read_analysis(path)
    except (OSError, anlz.AnlzError):
        return None


def _marks(a: anlz.Analysis) -> list[PhraseMark]:
    assert a.structure is not None
    return [PhraseMark(p.beat, p.name) for p in a.structure.phrases]


def _check_bars(bars_left: Sequence[int]) -> list[int]:
    out = sorted(set(bars_left), reverse=True)
    if any(not 1 <= b <= MAX_BARS_LEFT for b in out):
        raise PluginError(ErrorCode.INVALID_INPUT, f"bars_left are 1 to {MAX_BARS_LEFT} bars")
    return out


CueType = Literal["memory", "hot", "both"]
POINT_NAMES = {"Intro", "Intro end", "Outro"}


def _is_point_name(comment: str) -> bool:
    return comment in POINT_NAMES or (
        comment.endswith(" bars left") and comment.split(" ", 1)[0].isdigit()
    )


def _colour_number(kind: int, colour: str | None) -> int | None:
    if colour is None:
        return None
    table = phrase_cues.MEMORY_COLOR if kind == 0 else phrase_cues.HOT_CUE_COLOR
    return table[colour]


def _label(kind: int) -> str:
    return "memory cue" if kind == 0 else f"hot cue {PAD_LETTERS.get(kind, kind)}"


@dataclass
class TrackCues:
    """What one track would get."""

    add: list[tuple[int, NewCue]] = field(default_factory=list)  # (Kind, cue)
    conflicts: list[tuple[int, NewCue, core_cues.Cue]] = field(default_factory=list)
    remove: list[core_cues.Cue] = field(default_factory=list)  # replaced hot cues
    recolour: list[tuple[core_cues.Cue, str]] = field(default_factory=list)

    def empty(self) -> bool:
        return not (self.add or self.remove or self.recolour)


def _track_cues(
    a: anlz.Analysis,
    existing: Sequence[core_cues.Cue],
    *,
    cue_type: CueType,
    bars: Sequence[int],
    intro_end: bool,
    colours: bool,
    replace: bool,
) -> TrackCues:
    out = TrackCues()
    if a.structure is None:
        return out
    beat_ms = [b.ms for b in a.beats]
    marks = _marks(a)

    def points(memory_ms: Sequence[int]) -> list[NewCue]:
        found = phrase_cues.plan_cues(
            beat_ms,
            marks,
            a.structure.end_beat if a.structure else 0,
            memory_ms,
            bars_left=bars,
            intro_end=intro_end,
        )
        if colours:
            return found
        return [NewCue(c.ms, c.beat, c.comment, None) for c in found]

    if cue_type in ("memory", "both"):
        out.add += [(0, c) for c in points([c.in_ms for c in existing if not c.is_hot])]
    if cue_type in ("hot", "both"):
        hot = [c for c in existing if c.is_hot and not c.is_loop]
        by_id = {c.id: c for c in existing}
        pads = phrase_cues.assign_pads(beat_ms, points([]), [(c.id, c.kind, c.in_ms) for c in hot])
        out.add += pads.add
        for kind, cue, old in pads.conflicts:
            if replace:
                out.remove.append(by_id[old])
                out.add.append((kind, cue))
            else:
                out.conflicts.append((kind, cue, by_id[old]))
    if colours:
        gone = {c.id for c in out.remove}
        for c in existing:
            if c.id in gone or c.coloured or not _is_point_name(c.comment):
                continue
            colour = phrase_cues.colour_for(c.comment, bars)
            if colour is None and c.comment.endswith(" bars left"):
                colour = phrase_cues.colour_for(c.comment, [int(c.comment.split(" ", 1)[0])])
            if colour is not None:
                out.recolour.append((c, colour))
    out.add.sort(key=lambda kc: (kc[1].ms, kc[0]))
    return out


def get_phrases(
    rt: Runtime,
    track_id: str,
    bars_left: list[int] | None = None,
    intro_end: bool = True,
    cue_type: CueType = "memory",
) -> TrackPhrases:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    t = idx.by_id.get(track_id)
    if t is None:
        raise PluginError(ErrorCode.NOT_FOUND, f"no track with ID {track_id}")
    bars = _check_bars(bars_left or list(phrase_cues.DEFAULT_BARS_LEFT))
    a = _analysis(lib, track_id)
    existing = sorted(cue_rows(lib.db(), [track_id]), key=lambda c: c.in_ms)
    phrases: list[PhraseInfo] = []
    plan = TrackCues()
    if a is not None and a.structure is not None:
        marks = a.structure.phrases
        end = min(a.structure.end_beat or len(a.beats), len(a.beats))
        for i, p in enumerate(marks):
            if not 1 <= p.beat <= len(a.beats):
                continue
            nxt = marks[i + 1].beat if i + 1 < len(marks) else end
            phrases.append(
                PhraseInfo(
                    name=p.name,
                    beat=p.beat,
                    at=core_cues.position(a.beats[p.beat - 1].ms),
                    bars=max(0, (nxt - p.beat) // phrase_cues.BEATS_PER_BAR),
                )
            )
        plan = _track_cues(
            a,
            existing,
            cue_type=cue_type,
            bars=bars,
            intro_end=intro_end,
            colours=True,
            replace=False,
        )
    return TrackPhrases(
        track=summary(t),
        analysed=a is not None,
        mood=a.structure.mood if a is not None and a.structure is not None else None,
        phrases=phrases,
        cues=[
            CueInfo(label=c.label, at=core_cues.position(c.in_ms), comment=c.comment)
            for c in existing
        ],
        would_add=[
            CueInfo(
                label=_label(kind), at=core_cues.position(c.ms), comment=c.comment, colour=c.colour
            )
            for kind, c in plan.add
        ],
        pads_taken=[
            CueInfo(
                label=f"{_label(kind)} (now {old.comment or 'a cue'} at "
                f"{core_cues.position(old.in_ms)})",
                at=core_cues.position(c.ms),
                comment=c.comment,
                colour=c.colour,
            )
            for kind, c, old in plan.conflicts
        ],
    )


def _describe(kind: int, c: NewCue) -> str:
    colour = f" ({c.colour})" if c.colour else ""
    return f"+ {_label(kind)} {c.comment}{colour} at {core_cues.position(c.ms)}"


def plan_phrase_cues(
    rt: Runtime,
    track_ids: list[str] | None = None,
    query: TrackQuery | None = None,
    max_existing_cues: int | None = 1,
    bars_left: list[int] | None = None,
    intro_end: bool = True,
    cue_type: CueType = "memory",
    colours: bool = True,
    replace_hot_cues_on: list[str] | None = None,
) -> Plan:
    """Cues at the intro, the end of the intro, the outro and N bars before the
    end, from Rekordbox's phrase analysis (FR-104, FR-105)."""
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    bars = _check_bars(bars_left if bars_left is not None else phrase_cues.DEFAULT_BARS_LEFT)
    if max_existing_cues is not None and max_existing_cues < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "max_existing_cues is 0 or more")
    replace = set(replace_hot_cues_on or [])
    if replace and cue_type == "memory":
        raise PluginError(ErrorCode.INVALID_INPUT, "replace_hot_cues_on needs cue_type hot or both")
    unknown = sorted(replace - set(idx.by_id))
    if unknown:
        raise PluginError(ErrorCode.NOT_FOUND, f"no track with ID {unknown[0]}")
    if track_ids is None and query is None:
        ids = [t.id for t in idx.tracks]
    else:
        ids = resolve_track_ids(rt, track_ids, query)
    tracks: list[IndexedTrack] = [idx.by_id[t] for t in ids]

    existing: dict[str, list[core_cues.Cue]] = {t.id: [] for t in tracks}
    for c in cue_rows(lib.db(), ids):
        existing[c.track_id].append(c)
    skipped: list[Skip] = []
    candidates = []
    for t in tracks:
        limit_applies = max_existing_cues is not None and t.id not in replace
        if limit_applies and len(existing[t.id]) > max_existing_cues:  # type: ignore[operator]
            skipped.append(Skip(track_id=t.id, reason="has_cues"))
        else:
            candidates.append(t)
    step(f"Reading the phrase analysis of {len(candidates)} track(s)")
    paths = analysis_paths(lib.db(), [t.id for t in candidates])

    planned: dict[str, TrackCues] = {}
    conflicts: dict[str, TrackCues] = {}
    for t in candidates:
        path = paths.get(t.id)
        if path is None:
            skipped.append(Skip(track_id=t.id, reason="not_analysed"))
            continue
        try:
            a = anlz.read_analysis(path)
        except (OSError, anlz.AnlzError):
            skipped.append(Skip(track_id=t.id, reason="unreadable_analysis"))
            continue
        if a is None:
            skipped.append(Skip(track_id=t.id, reason="no_beat_grid"))
            continue
        if a.structure is None or not a.structure.phrases:
            skipped.append(Skip(track_id=t.id, reason="no_phrases"))
            continue
        tc = _track_cues(
            a,
            existing[t.id],
            cue_type=cue_type,
            bars=bars,
            intro_end=intro_end,
            colours=colours,
            replace=t.id in replace,
        )
        if tc.conflicts:
            conflicts[t.id] = tc
            skipped.append(Skip(track_id=t.id, reason="hot_cue_pads_taken"))
            if cue_type == "both":  # the memory cues and colours still go ahead
                tc = TrackCues(add=[kc for kc in tc.add if kc[0] == 0], recolour=tc.recolour)
            else:
                continue
        if tc.empty():
            skipped.append(Skip(track_id=t.id, reason="no_change"))
        else:
            planned[t.id] = tc

    n_add = sum(len(tc.add) for tc in planned.values())
    n_remove = sum(len(tc.remove) for tc in planned.values())
    n_colour = sum(len(tc.recolour) for tc in planned.values())
    step(
        f"{n_add} cue(s) to add, {n_remove} hot cue(s) to replace and {n_colour} to colour "
        f"on {len(planned)} track(s)"
    )
    changes = []
    for tid, tc in planned.items():
        after = [_describe(kind, c) for kind, c in tc.add]
        after += [
            f"- {c.label} {c.comment} at {core_cues.position(c.in_ms)} (replaced)"
            for c in tc.remove
        ]
        after += [f"colour {c.label} {c.comment} {colour}" for c, colour in tc.recolour]
        changes.append(
            Change(
                track_id=tid,
                label=label(idx.by_id[tid], tid),
                field="cues",
                before=[
                    f"{c.label} {c.comment} at {core_cues.position(c.in_ms)}".replace("  ", " ")
                    for c in sorted(existing[tid], key=lambda c: c.in_ms)
                ],
                after=after,
            )
        )

    warnings = []
    if cue_type in ("memory", "both"):
        warnings.append(
            "Memory cue points within two beats of a memory cue the track already has are left out."
        )
    if cue_type in ("hot", "both"):
        warnings.append(
            "Hot cues go on pads in time order from A. A point with a hot cue within two beats "
            "keeps that cue; a pad holding another cue is never changed unless the track is in "
            "replace_hot_cues_on."
        )
    if n_remove:
        warnings.append(
            f"{n_remove} existing hot cue(s) on {sum(bool(tc.remove) for tc in planned.values())} "
            "track(s) will be REMOVED and replaced: see the - lines."
        )
    if conflicts:
        lines = []
        for tid, tc in list(conflicts.items())[:20]:
            pads = ", ".join(
                f"{PAD_LETTERS[k]} has {old.comment or 'a cue'} at {core_cues.position(old.in_ms)}"
                f" (wanted: {new.comment})"
                for k, new, old in tc.conflicts
            )
            lines.append(f"{label(idx.by_id[tid], tid)} [{tid}]: {pads}")
        more = f" (first 20 of {len(conflicts)})" if len(conflicts) > 20 else ""
        warnings.append(
            f"{len(conflicts)} track(s) have hot cue pads already taken{more}; ask the user, "
            "track by track, which to replace, then plan again with replace_hot_cues_on: "
            + "; ".join(lines)
        )
    if colours:
        warnings.append(
            "Colours: Intro green, Intro end aqua, 32 bars left orange, 16 bars left red, Outro "
            "purple. Uncoloured cues named like these are coloured too."
        )
    warnings.append("Rekordbox writes the new cues to a USB stick at its next export or sync.")
    reasons = Counter(s.reason for s in skipped if s.reason != "hot_cue_pads_taken")
    hints = {
        "has_cues": "already have more cues than max_existing_cues",
        "not_analysed": "have no analysis file: analyse them in Rekordbox",
        "no_phrases": "have no phrase analysis: turn on Phrase in Rekordbox's analysis "
        "settings and re-analyse them",
        "no_beat_grid": "have no beat grid",
        "unreadable_analysis": "have an analysis file TrackChat can't read",
        "no_change": "already have cues at every point",
    }
    for reason, n in reasons.most_common():
        warnings.append(f"{n} track(s) skipped as {reason}: they {hints[reason]}.")

    remove = {tid: [c.id for c in tc.remove] for tid, tc in planned.items() if tc.remove}
    add = {
        tid: [
            writes_prb.CueRow(
                kind, c.ms, phrase_cues.frames(c.ms), c.comment, _colour_number(kind, c.colour)
            )
            for kind, c in tc.add
        ]
        for tid, tc in planned.items()
        if tc.add
    }
    recolour = {
        tid: {c.id: _colour_number(c.kind, colour) or 0 for c, colour in tc.recolour}
        for tid, tc in planned.items()
        if tc.recolour
    }

    def run(db: Any) -> Outcome:
        writes_prb.remove_cues(db, remove)
        writes_prb.set_cue_colours(db, recolour)
        writes_prb.add_cues(db, add)
        return Outcome(len(planned))

    what = {"memory": "memory cue(s)", "hot": "hot cue(s)", "both": "cue(s)"}[cue_type]
    return register_plan(
        rt,
        lib,
        state,
        kind="cues",
        summary=f"Add {n_add} {what} from phrases to {len(planned)} track(s)"
        + (f", replacing {n_remove} hot cue(s)" if n_remove else "")
        + (f", colouring {n_colour}" if n_colour else ""),
        changes=changes,
        affected_count=len(planned),
        engine="prb",
        run=run,
        skipped=skipped,
        warnings=warnings,
    )


RemoveType = Literal["hot", "memory", "any"]


def plan_remove_cues(
    rt: Runtime,
    track_ids: list[str] | None = None,
    query: TrackQuery | None = None,
    cue_type: RemoveType = "any",
    pads: list[str] | None = None,
    comments: list[str] | None = None,
) -> Plan:
    """Remove point cues and loops matching every filter given (FR-106). Tracks
    must be named with track_ids or a query: there is no whole-library default."""
    if track_ids is None and query is None:
        raise PluginError(ErrorCode.INVALID_INPUT, "give track_ids or a query")
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    ids = resolve_track_ids(rt, track_ids, query)
    letters = {v: k for k, v in PAD_LETTERS.items()}
    kinds = None
    if pads:
        bad = [p for p in pads if p.upper() not in letters]
        if bad:
            raise PluginError(ErrorCode.INVALID_INPUT, f"pads are A to H, not {bad[0]!r}")
        kinds = {letters[p.upper()] for p in pads}
        if cue_type == "memory":
            raise PluginError(ErrorCode.INVALID_INPUT, "pads are for hot cues")
    want_comments = None if comments is None else {c.strip().casefold() for c in comments}

    def matches(c: core_cues.Cue) -> bool:
        if (cue_type == "hot" and not c.is_hot) or (cue_type == "memory" and c.is_hot):
            return False
        if kinds is not None and c.kind not in kinds:
            return False
        return want_comments is None or c.comment.strip().casefold() in want_comments

    by_track: dict[str, list[core_cues.Cue]] = {}
    for c in cue_rows(lib.db(), ids):
        if matches(c):
            by_track.setdefault(c.track_id, []).append(c)
    changes = [
        Change(
            track_id=tid,
            label=label(idx.by_id[tid], tid),
            field="cues",
            before=[
                f"{c.label} {c.comment} at {core_cues.position(c.in_ms)}".replace("  ", " ")
                for c in sorted(cs, key=lambda c: c.in_ms)
            ],
            after="removed",
        )
        for tid, cs in by_track.items()
    ]
    n = sum(len(cs) for cs in by_track.values())
    remove = {tid: [c.id for c in cs] for tid, cs in by_track.items()}
    warnings = [
        f"{n} cue(s) will be deleted from {len(by_track)} track(s), with their comments and "
        "colours. Only a backup brings them back.",
        "Rekordbox writes the new cue list to a USB stick at its next export or sync.",
    ]
    if not changes:
        warnings.append("No cues match.")
    return register_plan(
        rt,
        lib,
        state,
        kind="cues",
        summary=f"Remove {n} cue(s) from {len(by_track)} track(s)",
        changes=changes,
        affected_count=len(by_track),
        engine="prb",
        run=lambda db: Outcome(writes_prb.remove_cues(db, remove)),
        warnings=warnings,
    )
