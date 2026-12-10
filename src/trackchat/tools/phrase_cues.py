"""`get_phrases` and `plan_phrase_cues` (spec §8.7, §9.18, FR-103, FR-104, D-35).

The phrases come from Rekordbox's own analysis files, which TrackChat only
reads. Cues are added to the database as memory cues, like Rekordbox adds
them; nothing on disk changes.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from trackchat.core import cues as core_cues
from trackchat.core import phrase_cues
from trackchat.core.phrase_cues import NewCue, PhraseMark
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


def _proposed(
    a: anlz.Analysis,
    memory_ms: Sequence[int],
    bars_left: Sequence[int],
    intro_end: bool,
) -> list[NewCue]:
    if a.structure is None:
        return []
    return phrase_cues.plan_cues(
        [b.ms for b in a.beats],
        _marks(a),
        a.structure.end_beat,
        memory_ms,
        bars_left=bars_left,
        intro_end=intro_end,
    )


def get_phrases(
    rt: Runtime,
    track_id: str,
    bars_left: list[int] | None = None,
    intro_end: bool = True,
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
    add: list[NewCue] = []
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
        add = _proposed(a, [c.in_ms for c in existing if not c.is_hot], bars, intro_end)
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
            CueInfo(label="memory cue", at=core_cues.position(c.ms), comment=c.comment) for c in add
        ],
    )


def plan_phrase_cues(
    rt: Runtime,
    track_ids: list[str] | None = None,
    query: TrackQuery | None = None,
    max_existing_cues: int | None = 1,
    bars_left: list[int] | None = None,
    intro_end: bool = True,
) -> Plan:
    """Memory cues at the intro, the end of the intro, the outro and N bars
    before the end, from Rekordbox's phrase analysis (FR-104)."""
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    bars = _check_bars(bars_left if bars_left is not None else phrase_cues.DEFAULT_BARS_LEFT)
    if max_existing_cues is not None and max_existing_cues < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "max_existing_cues is 0 or more")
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
        if max_existing_cues is not None and len(existing[t.id]) > max_existing_cues:
            skipped.append(Skip(track_id=t.id, reason="has_cues"))
        else:
            candidates.append(t)
    step(f"Reading the phrase analysis of {len(candidates)} track(s)")
    paths = analysis_paths(lib.db(), [t.id for t in candidates])

    add: dict[str, list[NewCue]] = {}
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
        memory = [c.in_ms for c in existing[t.id] if not c.is_hot]
        new = _proposed(a, memory, bars, intro_end)
        if new:
            add[t.id] = new
        else:
            skipped.append(Skip(track_id=t.id, reason="no_change"))
    n_cues = sum(len(v) for v in add.values())
    step(f"{n_cues} memory cue(s) to add on {len(add)} track(s)")

    changes = [
        Change(
            track_id=tid,
            label=label(idx.by_id[tid], tid),
            field="memory cues",
            before=[
                f"{c.label} at {core_cues.position(c.in_ms)}"
                for c in sorted(existing[tid], key=lambda c: c.in_ms)
            ],
            after=[f"{c.comment} at {core_cues.position(c.ms)}" for c in new],
        )
        for tid, new in add.items()
    ]
    reasons = Counter(s.reason for s in skipped)
    warnings = [
        "Cues are added as memory cues; hot cues are left as they are. Points within two "
        "beats of a memory cue the track already has are left out.",
        "Rekordbox writes the new cues to a USB stick at its next export or sync.",
    ]
    hints = {
        "has_cues": "already have more cues than max_existing_cues",
        "not_analysed": "have no analysis file: analyse them in Rekordbox",
        "no_phrases": "have no phrase analysis: turn on Phrase in Rekordbox's analysis "
        "settings and re-analyse them",
        "no_beat_grid": "have no beat grid",
        "unreadable_analysis": "have an analysis file TrackChat can't read",
        "no_change": "already have memory cues at every point",
    }
    for reason, n in reasons.most_common():
        warnings.append(f"{n} track(s) skipped as {reason}: they {hints[reason]}.")
    cue_map = {
        tid: [(c.ms, phrase_cues.frames(c.ms), c.comment) for c in new] for tid, new in add.items()
    }
    return register_plan(
        rt,
        lib,
        state,
        kind="cues",
        summary=f"Add {n_cues} memory cue(s) from phrases to {len(add)} track(s)",
        changes=changes,
        affected_count=len(add),
        engine="prb",
        run=lambda db: Outcome(writes_prb.add_memory_cues(db, cue_map)),
        skipped=skipped,
        warnings=warnings,
    )
