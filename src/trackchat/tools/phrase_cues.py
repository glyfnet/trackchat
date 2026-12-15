"""`get_phrases`, `plan_phrase_cues`, `plan_remove_cues`,
`list_cue_colour_schemes` (spec §8.7, §9.18, FR-103 to FR-108, D-35 to D-37).

The phrases come from Rekordbox's own analysis files, which TrackChat only
reads. Cues are added to the database as memory cues, hot cues or both, at
the mix points and the drops, breakdowns and choruses, coloured by the
scheme the user picked, like Rekordbox adds them; nothing on disk changes.
Hot cues already on a pad are replaced only on tracks the user names after
seeing them (D-36).
"""

from __future__ import annotations

import dataclasses
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from trackchat import config
from trackchat.config import ConfigState, CueSettings, LeadInTo, MemoryCues
from trackchat.core import cue_schemes, cue_svg, hot_cue_patterns, phrase_cues
from trackchat.core import cues as core_cues
from trackchat.core.phrase_cues import PAD_LETTERS, NewCue, PhraseMark
from trackchat.core.track import IndexedTrack
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import anlz, writes_prb
from trackchat.library.reads import analysis_paths, cue_rows
from trackchat.library.session import Library
from trackchat.models.phrases import (
    ColourScheme,
    ColourSchemes,
    CueInfo,
    CueSettingsResult,
    HotCuePatternInfo,
    HotCuePatterns,
    PhraseInfo,
    SchemeRow,
    TrackPhrases,
)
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
Section = Literal["verse", "build", "drop", "breakdown", "chorus", "bridge"]


def _scheme(state: ConfigState, name: str | None) -> cue_schemes.Scheme:
    """The named scheme, else config's `[cues] colour_scheme` or
    `cue_colour_scheme`, else the default."""
    chosen = name or state.config.cues.colour_scheme or state.config.cue_colour_scheme
    scheme = cue_schemes.get_scheme(chosen)
    if scheme is None:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"no colour scheme {chosen!r}; the schemes are {', '.join(cue_schemes.SCHEMES)}",
        )
    return scheme


def _pattern(state: ConfigState, name: str | None) -> hot_cue_patterns.Pattern:
    chosen = name or state.config.cues.hot_cue_pattern or hot_cue_patterns.DEFAULT_PATTERN
    pattern = hot_cue_patterns.get_pattern(chosen)
    if pattern is None:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"no hot cue pattern {chosen!r}; the patterns are "
            + ", ".join(hot_cue_patterns.PATTERNS),
        )
    return pattern


@dataclass(frozen=True)
class CuePrefs:
    """What to add: the call's choices, else config's [cues] (FR-113, D-41)."""

    pattern: hot_cue_patterns.Pattern
    scheme: cue_schemes.Scheme
    memory_cues: MemoryCues
    bars: list[int]
    sections: list[str]  # for memory_cues "sections"
    intro_end: bool
    lead_in: list[int]  # memory cues this many bars before ...
    lead_in_to: LeadInTo  # ... each hot cue point, or every phrase change
    memory_at_hot_cues: bool  # False: no memory cue where a hot cue is (FR-116)

    @property
    def memory_sections(self) -> list[str]:
        return list(phrase_cues.SECTIONS) if self.memory_cues == "every_phrase" else self.sections


#: A custom_colours value that drops the key, back to the scheme's colour.
SCHEME_COLOUR = "scheme"


def _custom(saved: dict[str, str], given: dict[str, str] | None) -> dict[str, str]:
    """The saved custom colours with the given ones over them; a key given as
    "scheme" goes back to the scheme's colour (FR-119)."""
    try:
        out = cue_schemes.check_custom(saved)
    except ValueError as exc:
        raise PluginError(
            ErrorCode.INVALID_INPUT, f"config.toml [cues] custom_colours: {exc}"
        ) from exc
    given = given or {}
    try:
        dropped = cue_schemes.check_custom(
            {k: "pink" for k, v in given.items() if v.strip().lower() == SCHEME_COLOUR}
        )
        out |= cue_schemes.check_custom(
            {k: v for k, v in given.items() if v.strip().lower() != SCHEME_COLOUR}
        )
    except ValueError as exc:
        raise PluginError(ErrorCode.INVALID_INPUT, str(exc)) from exc
    return {k: v for k, v in out.items() if k not in dropped}


def _prefs(
    state: ConfigState,
    *,
    hot_cue_pattern: str | None = None,
    colour_scheme: str | None = None,
    memory_cues: MemoryCues | None = None,
    bars_left: Sequence[int] | None = None,
    sections: Sequence[str] | None = None,
    intro_end: bool | None = None,
    lead_in_bars: Sequence[int] | None = None,
    lead_in_to: LeadInTo | None = None,
    memory_at_hot_cues: bool | None = None,
    custom_colours: dict[str, str] | None = None,
) -> CuePrefs:
    saved = state.config.cues
    wanted = list(saved.sections if sections is None else sections)
    unknown = [x for x in wanted if x not in phrase_cues.SECTIONS]
    if unknown:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"no section {unknown[0]!r}; the sections are {', '.join(phrase_cues.SECTIONS)}",
        )
    custom = _custom(saved.custom_colours, custom_colours)
    return CuePrefs(
        pattern=_pattern(state, hot_cue_pattern),
        scheme=_scheme(state, colour_scheme).with_custom(custom),
        memory_cues=memory_cues or saved.memory_cues,
        bars=_check_bars(saved.bars_left if bars_left is None else bars_left),
        sections=wanted,
        intro_end=saved.intro_end if intro_end is None else intro_end,
        lead_in=_check_bars(saved.lead_in_bars if lead_in_bars is None else lead_in_bars),
        lead_in_to=lead_in_to or saved.lead_in_to,
        memory_at_hot_cues=(
            saved.memory_at_hot_cues if memory_at_hot_cues is None else memory_at_hot_cues
        ),
    )


def _colour_name(c: core_cues.Cue) -> str | None:
    """The colour an existing cue has, as a scheme colour name (None: other or none)."""
    table = phrase_cues.HOT_CUE_COLOR if c.is_hot else phrase_cues.MEMORY_COLOR
    number = c.colour if c.is_hot else c.color
    return next((name for name, n in table.items() if n == number), None)


def _trackchat_name(comment: str) -> bool:
    """A point name TrackChat gives its cues ("Intro", "Drop 2", "16 bars left")."""
    return (
        comment == "Intro end"
        or cue_schemes.parse_bars_before(comment) is not None
        or (
            cue_schemes.role_of(comment) is not None
            or cue_schemes.parse_bars_left(comment) is not None
        )
    )


def _target_colour(
    comment: str,
    bars: Sequence[int],
    scheme: cue_schemes.Scheme,
    *,
    hot: bool = False,
    lead_in: Sequence[int] = cue_schemes.DEFAULT_LEAD_IN,
) -> str | None:
    """The scheme's colour for an existing cue TrackChat named, or None."""
    own = cue_schemes.parse_bars_left(comment)
    before = cue_schemes.parse_bars_before(comment)
    return cue_schemes.colour_for(
        comment,
        [*bars, *([own] if own else [])],
        scheme,
        hot=hot,
        lead_in=sorted({*lead_in, *([before[0]] if before else [])}),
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
    prefs: CuePrefs,
    colours: bool = True,
    replace: bool = False,
    recolour: bool = False,
    redo: bool = False,
) -> TrackCues:
    out = TrackCues()
    if a.structure is None:
        return out
    beat_ms = [b.ms for b in a.beats]
    marks = _marks(a)

    scheme = prefs.scheme if colours else None
    bars = prefs.bars

    def points(memory_ms: Sequence[int], sections: Sequence[str]) -> list[NewCue]:
        return phrase_cues.plan_cues(
            beat_ms,
            marks,
            a.structure.end_beat if a.structure else 0,
            memory_ms,
            bars_left=bars,
            intro_end=prefs.intro_end,
            mood=a.structure.mood if a.structure else None,
            sections=sections,
            scheme=scheme,
        )

    def all_points() -> list[NewCue]:
        return points([], phrase_cues.SECTIONS)

    hot = [c for c in existing if c.is_hot and not c.is_loop]
    if cue_type in ("hot", "both"):
        by_id = {c.id: c for c in existing}
        # Every phrase start is offered; the pattern picks (D-41).
        layout = hot_cue_patterns.layout(prefs.pattern, all_points())
        if redo:  # D-39: TrackChat's own hot cues are laid out again
            ours = [c for c in hot if _trackchat_name(c.comment)]
            in_place = {
                c.id
                for c in ours
                for kind, pt in layout
                if c.kind == kind
                and abs(phrase_cues.nearest_beat(beat_ms, c.in_ms) - pt.beat)
                < phrase_cues.MIN_GAP_BEATS
            }
            out.remove += [c for c in ours if c.id not in in_place]
            hot = [c for c in hot if c.id in in_place or not _trackchat_name(c.comment)]
        pads = phrase_cues.assign_pads(beat_ms, layout, [(c.id, c.kind, c.in_ms) for c in hot])
        out.add += pads.add
        for kind, cue, old in pads.conflicts:
            if replace:
                out.remove.append(by_id[old])
                hot = [c for c in hot if c.id != old]
                out.add.append((kind, cue))
            else:
                out.conflicts.append((kind, cue, by_id[old]))
    if cue_type in ("memory", "both"):
        # Where a hot cue is or will be (FR-116): memory cues leave it alone
        # unless memory_at_hot_cues; lead-ins always do (D-42).
        hot_ms = [c.in_ms for c in hot] + [c.ms for _, c in out.add]
        memory_ms = [c.in_ms for c in existing if not c.is_hot]
        memory = points(
            memory_ms + ([] if prefs.memory_at_hot_cues else hot_ms), prefs.memory_sections
        )
        if prefs.lead_in:  # D-42: lead-ins before hot cue points or every phrase change
            if prefs.lead_in_to == "every_phrase":
                targets = [
                    pt for pt in all_points() if cue_schemes.parse_bars_left(pt.comment) is None
                ]
            else:
                targets = [pt for _, pt in hot_cue_patterns.layout(prefs.pattern, all_points())]
            memory += phrase_cues.lead_ins(
                beat_ms,
                targets,
                prefs.lead_in,
                [c.in_ms for c in existing if not c.is_loop and not c.is_hot]
                + hot_ms
                + [c.ms for c in memory],
                phrase_cues.phrase_starts(marks, a.structure.mood if a.structure else None),
                scheme,
            )
        out.add += [(0, c) for c in memory]
    if scheme is not None:
        gone = {c.id for c in out.remove}
        kept = [c for c in existing if c.id not in gone and not c.is_loop]

        def target(c: core_cues.Cue) -> str | None:
            if c.coloured and not recolour:
                return None
            return _target_colour(c.comment, bars, scheme, hot=c.is_hot, lead_in=prefs.lead_in)

        # FR-117: a memory cue on a hot cue's spot takes the hot cue's colour,
        # when it is one memory cues have.
        hot_colour: dict[int, str] = {}
        for c in kept:
            if c.is_hot:
                colour = target(c)
                if colour is not None and colour != _colour_name(c):
                    out.recolour.append((c, colour))
                colour = colour or _colour_name(c)
                if colour is not None:
                    hot_colour[phrase_cues.nearest_beat(beat_ms, c.in_ms)] = colour
        hot_colour |= {c.beat: c.colour for k, c in out.add if k > 0 and c.colour}

        def at_hot_cue(beat: int) -> str | None:
            return next(
                (col for b, col in hot_colour.items() if abs(b - beat) < phrase_cues.MIN_GAP_BEATS),
                None,
            )

        out.add = [
            (k, dataclasses.replace(c, colour=at_hot_cue(c.beat) or c.colour) if k == 0 else c)
            for k, c in out.add
        ]
        for c in kept:
            if not c.is_hot:
                colour = target(c)
                if colour is not None:
                    beat = phrase_cues.nearest_beat(beat_ms, c.in_ms)
                    colour = at_hot_cue(beat) or colour
                if colour is not None and colour != _colour_name(c):
                    out.recolour.append((c, colour))
    out.add.sort(key=lambda kc: (kc[1].ms, kc[0]))
    return out


def get_phrases(
    rt: Runtime,
    track_id: str,
    bars_left: list[int] | None = None,
    intro_end: bool | None = None,
    cue_type: CueType = "memory",
    sections: list[Section] | None = None,
    colour_scheme: str | None = None,
    hot_cue_pattern: str | None = None,
    memory_cues: MemoryCues | None = None,
    lead_in_bars: list[int] | None = None,
    lead_in_to: LeadInTo | None = None,
    memory_at_hot_cues: bool | None = None,
    custom_colours: dict[str, str] | None = None,
) -> TrackPhrases:
    state = rt.load_config()
    prefs = _prefs(
        state,
        hot_cue_pattern=hot_cue_pattern,
        colour_scheme=colour_scheme,
        memory_cues=memory_cues,
        bars_left=bars_left,
        sections=sections,
        intro_end=intro_end,
        lead_in_bars=lead_in_bars,
        lead_in_to=lead_in_to,
        memory_at_hot_cues=memory_at_hot_cues,
        custom_colours=custom_colours,
    )
    lib = rt.library(state)
    idx = lib.index()
    t = idx.by_id.get(track_id)
    if t is None:
        raise PluginError(ErrorCode.NOT_FOUND, f"no track with ID {track_id}")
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
            prefs=prefs,
        )
    return TrackPhrases(
        track=summary(t),
        analysed=a is not None,
        mood=a.structure.mood if a is not None and a.structure is not None else None,
        phrases=phrases,
        cues=[
            CueInfo(
                label=c.label,
                at=core_cues.position(c.in_ms),
                comment=c.comment,
                colour=_colour_name(c) if c.coloured else None,
            )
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
    also = f" [also {', '.join(c.also)}]" if c.also else ""
    return f"+ {_label(kind)} {c.comment}{colour}{also} at {core_cues.position(c.ms)}"


def plan_phrase_cues(
    rt: Runtime,
    track_ids: list[str] | None = None,
    query: TrackQuery | None = None,
    max_existing_cues: int | None = 1,
    bars_left: list[int] | None = None,
    intro_end: bool | None = None,
    cue_type: CueType = "memory",
    colours: bool = True,
    replace_hot_cues_on: list[str] | None = None,
    sections: list[Section] | None = None,
    colour_scheme: str | None = None,
    recolour: bool = False,
    redo_hot_cues: bool = False,
    hot_cue_pattern: str | None = None,
    memory_cues: MemoryCues | None = None,
    lead_in_bars: list[int] | None = None,
    lead_in_to: LeadInTo | None = None,
    memory_at_hot_cues: bool | None = None,
    custom_colours: dict[str, str] | None = None,
) -> Plan:
    """Cues at the intro, the end of the intro, the outro, N bars before the
    end and the start of each drop, breakdown or chorus, from Rekordbox's
    phrase analysis (FR-104, FR-105, FR-108), coloured by a scheme (FR-107)."""
    state = rt.load_config()
    prefs = _prefs(
        state,
        hot_cue_pattern=hot_cue_pattern,
        colour_scheme=colour_scheme,
        memory_cues=memory_cues,
        bars_left=bars_left,
        sections=sections,
        intro_end=intro_end,
        lead_in_bars=lead_in_bars,
        lead_in_to=lead_in_to,
        memory_at_hot_cues=memory_at_hot_cues,
        custom_colours=custom_colours,
    )
    scheme, bars = prefs.scheme, prefs.bars
    if recolour and not colours:
        raise PluginError(ErrorCode.INVALID_INPUT, "recolour needs colours on")
    lib = rt.library(state)
    idx = lib.index()
    if max_existing_cues is not None and max_existing_cues < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "max_existing_cues is 0 or more")
    replace = set(replace_hot_cues_on or [])
    if replace and cue_type == "memory":
        raise PluginError(ErrorCode.INVALID_INPUT, "replace_hot_cues_on needs cue_type hot or both")
    if redo_hot_cues and cue_type == "memory":
        raise PluginError(ErrorCode.INVALID_INPUT, "redo_hot_cues needs cue_type hot or both")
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
            prefs=prefs,
            colours=colours,
            replace=t.id in replace,
            recolour=recolour,
            redo=redo_hot_cues,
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
        what = (
            "every phrase change"
            if prefs.memory_cues == "every_phrase"
            else "the mix points and " + ", ".join(prefs.sections)
        )
        warnings.append(
            f"Memory cues at {what}, plus the countdown. Each cue is named for the phrase that "
            "starts there; a bar point on a phrase start takes the phrase's name ([also ...]). "
            "Points within two beats of a memory cue the track already has are left out"
            + ("." if prefs.memory_at_hot_cues else ", and so are points where a hot cue is.")
            + (
                f" Lead-ins: memory cues {' and '.join(map(str, prefs.lead_in))} bars before "
                + (
                    "every phrase change"
                    if prefs.lead_in_to == "every_phrase"
                    else f"each hot cue point of {prefs.pattern.title}"
                )
                + ", unless a hot or memory cue is already within two beats."
                if prefs.lead_in
                else ""
            )
        )
    if cue_type in ("hot", "both"):
        warnings.append(
            f"Hot cues follow the pattern {prefs.pattern.title}: "
            + "; ".join(f"{pad} {what}" for pad, what in prefs.pattern.rows)
            + ". A point used once leaves later pads it would fill empty. A point with a hot "
            "cue within two beats keeps that cue; a pad holding another cue is never changed "
            "unless the track is in replace_hot_cues_on"
            + (
                ", and redo_hot_cues removes TrackChat-named hot cues that aren't in this layout."
                if redo_hot_cues
                else "."
            )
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
        rows = ", ".join(f"{point} {colour}" for point, colour in scheme.rows(bars))
        warnings.append(
            f"Colours ({scheme.title}): {rows}. "
            + (
                "Cues TrackChat named before are recoloured to this scheme."
                if recolour
                else "Uncoloured cues named like these are coloured too."
            )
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
    colour_ops = {
        tid: {c.id: _colour_number(c.kind, colour) or 0 for c, colour in tc.recolour}
        for tid, tc in planned.items()
        if tc.recolour
    }

    def run(db: Any) -> Outcome:
        writes_prb.remove_cues(db, remove)
        writes_prb.set_cue_colours(db, colour_ops)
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
    on_hot_cues: bool = False,
) -> Plan:
    """Remove point cues and loops matching every filter given (FR-106). Tracks
    must be named with track_ids or a query: there is no whole-library default.
    on_hot_cues: only memory cues within 2 beats of one of the track's hot
    cues, at the track's BPM (FR-118)."""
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
    if on_hot_cues and (cue_type == "hot" or pads):
        raise PluginError(ErrorCode.INVALID_INPUT, "on_hot_cues removes memory cues only")
    want_comments = None if comments is None else {c.strip().casefold() for c in comments}

    def matches(c: core_cues.Cue) -> bool:
        if (cue_type == "hot" and not c.is_hot) or (cue_type == "memory" and c.is_hot):
            return False
        if kinds is not None and c.kind not in kinds:
            return False
        if want_comments is None:
            return True
        # A shared name ("Drop / Intro end") matches either of its parts (D-40).
        whole = c.comment.strip()
        parts = {whole, *(part.strip() for part in cue_schemes.split_name(whole) if part)}
        return any(part.casefold() in want_comments for part in parts)

    rows = cue_rows(lib.db(), ids)
    hot_ms: dict[str, list[int]] = {}
    for c in rows:
        if c.is_hot and not c.is_loop:
            hot_ms.setdefault(c.track_id, []).append(c.in_ms)

    def on_a_hot_cue(c: core_cues.Cue) -> bool:
        if c.is_hot or c.is_loop:
            return False
        t = idx.by_id.get(c.track_id)
        bpm = t.bpm if t is not None and t.bpm else 120.0
        gap = phrase_cues.MIN_GAP_BEATS * 60000 / bpm
        return any(abs(c.in_ms - ms) < gap for ms in hot_ms.get(c.track_id, []))

    by_track: dict[str, list[core_cues.Cue]] = {}
    for c in rows:
        if matches(c) and (not on_hot_cues or on_a_hot_cue(c)):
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


#: The example track the scheme pictures use (FR-120): (bar, Rekordbox phrase).
EXAMPLE_PHRASES = (
    (0, "Intro"),
    (24, "Up"),
    (32, "Chorus"),
    (64, "Down"),
    (80, "Up"),
    (88, "Chorus"),
    (120, "Outro"),
)
EXAMPLE_BARS = 136


def _example_svg(prefs: CuePrefs) -> str:
    """The example track with the cues prefs would add, coloured, as SVG."""
    beats = [anlz.Beat(i % 4 + 1, 128.0, i * 469) for i in range(EXAMPLE_BARS * 4 + 1)]
    phrases = tuple(anlz.Phrase(bar * 4 + 1, 1, name) for bar, name in EXAMPLE_PHRASES)
    a = anlz.Analysis(beats, anlz.Structure("high", EXAMPLE_BARS * 4 + 1, phrases))
    tc = _track_cues(a, [], cue_type="both", prefs=prefs)
    starts = sorted(phrase_cues.phrase_starts(_marks(a), "high").items())
    ends = [b for b, _ in starts[1:]] + [EXAMPLE_BARS * 4 + 1]
    return cue_svg.render(
        f"{prefs.scheme.title}: an example track (colours approximate)",
        EXAMPLE_BARS * 4 + 1,
        [(b, end, name) for (b, name), end in zip(starts, ends, strict=True)],
        [(c.beat, c.comment, c.colour) for k, c in tc.add if k == 0],
        [(PAD_LETTERS.get(k, "?"), c.beat, c.comment, c.colour) for k, c in tc.add if k > 0],
        prefs.scheme.rows(prefs.bars, prefs.lead_in),
    )


def _scheme_info(s: cue_schemes.Scheme, prefs: CuePrefs, svg: bool) -> ColourScheme:
    return ColourScheme(
        name=s.name,
        title=s.title,
        description=s.description,
        source=s.source,
        rows=[SchemeRow(point=pt, colour=c) for pt, c in s.rows(prefs.bars, prefs.lead_in)],
        table=cue_schemes.table(s, prefs.bars, prefs.lead_in),
        svg=_example_svg(dataclasses.replace(prefs, scheme=s)) if svg else "",
    )


def list_cue_colour_schemes(
    rt: Runtime,
    bars_left: list[int] | None = None,
    lead_in_bars: list[int] | None = None,
    colour_scheme: str | None = None,
    custom_colours: dict[str, str] | None = None,
    svg: bool = True,
) -> ColourSchemes:
    """The colour schemes, each as a table and an example picture, for the user
    to pick one (FR-107, FR-120), and in_use: the chosen (or saved) scheme with
    the custom colours (saved, with the given ones over them) (FR-119)."""
    state = rt.load_config()
    prefs = _prefs(
        state,
        colour_scheme=colour_scheme,
        bars_left=bars_left,
        lead_in_bars=lead_in_bars,
        custom_colours=custom_colours,
    )
    current = state.config.cues.colour_scheme or state.config.cue_colour_scheme
    return ColourSchemes(
        current=current if current in cue_schemes.SCHEMES else cue_schemes.DEFAULT_SCHEME,
        schemes=[_scheme_info(s, prefs, svg) for s in cue_schemes.SCHEMES.values()],
        in_use=_scheme_info(prefs.scheme, prefs, svg),
    )


def list_hot_cue_patterns(rt: Runtime) -> HotCuePatterns:
    """The hot cue patterns from published guides, each as a table (FR-112)."""
    state = rt.load_config()
    current = state.config.cues.hot_cue_pattern or hot_cue_patterns.DEFAULT_PATTERN
    return HotCuePatterns(
        current=current
        if current in hot_cue_patterns.PATTERNS
        else hot_cue_patterns.DEFAULT_PATTERN,
        patterns=[
            HotCuePatternInfo(
                name=p.name,
                title=p.title,
                description=p.description,
                source=p.source,
                table=hot_cue_patterns.table(p),
            )
            for p in hot_cue_patterns.PATTERNS.values()
        ],
    )


def _settings_result(state: ConfigState, message: str) -> CueSettingsResult:
    c = state.config.cues
    try:
        prefs = _prefs(state)
        colour_table = cue_schemes.table(prefs.scheme, prefs.bars, prefs.lead_in)
    except PluginError as exc:  # a bad name in config.toml: still show the rest
        colour_table = f"(no table: {exc})"
    return CueSettingsResult(
        config_path=str(state.path),
        hot_cue_pattern=c.hot_cue_pattern or hot_cue_patterns.DEFAULT_PATTERN,
        colour_scheme=c.colour_scheme or state.config.cue_colour_scheme,
        memory_cues=c.memory_cues,
        bars_left=list(c.bars_left),
        sections=list(c.sections),
        intro_end=c.intro_end,
        lead_in_bars=list(c.lead_in_bars),
        lead_in_to=c.lead_in_to,
        memory_at_hot_cues=c.memory_at_hot_cues,
        custom_colours=dict(c.custom_colours),
        colour_table=colour_table,
        message=message,
    )


def get_cue_settings(rt: Runtime) -> CueSettingsResult:
    """The cue settings every chat uses: config.toml's [cues] (FR-113)."""
    state = rt.load_config()
    return _settings_result(state, "Saved settings; a call's own arguments override them.")


def save_cue_settings(
    rt: Runtime,
    hot_cue_pattern: str | None = None,
    colour_scheme: str | None = None,
    memory_cues: MemoryCues | None = None,
    bars_left: list[int] | None = None,
    sections: list[Section] | None = None,
    intro_end: bool | None = None,
    lead_in_bars: list[int] | None = None,
    lead_in_to: LeadInTo | None = None,
    memory_at_hot_cues: bool | None = None,
    custom_colours: dict[str, str] | None = None,
) -> CueSettingsResult:
    """Save cue settings in config.toml's [cues] for every chat (FR-113, D-41).
    Only the settings given change. Never the library, writes or other settings."""
    state = rt.load_config()
    if state.problem:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"{state.path}: {state.problem}. The user must fix the file first",
        )
    prefs = _prefs(  # checks every name before anything is saved
        state,
        hot_cue_pattern=hot_cue_pattern,
        colour_scheme=colour_scheme,
        memory_cues=memory_cues,
        bars_left=bars_left,
        sections=sections,
        intro_end=intro_end,
        lead_in_bars=lead_in_bars,
        lead_in_to=lead_in_to,
        memory_at_hot_cues=memory_at_hot_cues,
        custom_colours=custom_colours,
    )
    old = state.config.cues
    new = CueSettings(
        hot_cue_pattern=prefs.pattern.name if hot_cue_pattern else old.hot_cue_pattern,
        colour_scheme=prefs.scheme.name if colour_scheme else old.colour_scheme,
        memory_cues=prefs.memory_cues,
        bars_left=prefs.bars,
        sections=prefs.sections,
        intro_end=prefs.intro_end,
        lead_in_bars=prefs.lead_in,
        lead_in_to=prefs.lead_in_to,
        memory_at_hot_cues=prefs.memory_at_hot_cues,
        custom_colours=prefs.scheme.custom,
    )
    try:
        saved = config.save_cue_settings(rt.data_dir, new)
    except (OSError, ValueError) as exc:
        raise PluginError(ErrorCode.WRITE_FAILED, f"config.toml was not changed: {exc}") from exc
    return _settings_result(saved, "Saved: every chat now uses these cue settings.")
