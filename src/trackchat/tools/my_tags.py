"""`plan_my_tags` (spec §8.2, FR-23)."""

from __future__ import annotations

from dataclasses import dataclass

from trackchat.core.track import normalise
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import writes_prb
from trackchat.library.reads import MyTagRow, my_tag_rows, song_tags
from trackchat.models.plan import Change, Plan, Skip
from trackchat.models.query import TrackQuery
from trackchat.runtime import Runtime
from trackchat.safety.plans import Outcome
from trackchat.tools.edit import label
from trackchat.tools.safety import register_plan
from trackchat.tools.search import resolve_track_ids


def _resolve(name: str, tags: list[MyTagRow], sections: dict[str, MyTagRow]) -> MyTagRow | None:
    """A tag by "Section/Tag" or by a name unique across sections; None if unknown."""
    want = normalise(name)
    if "/" in name:
        sec, _, tag = name.partition("/")
        hits = [
            t
            for t in tags
            if normalise(t.name) == normalise(tag)
            and t.parent_id in sections
            and normalise(sections[t.parent_id].name) == normalise(sec)
        ]
        if hits:
            return hits[0]
    hits = [t for t in tags if normalise(t.name) == want]
    if len(hits) > 1:
        options = " | ".join(
            f"{sections[t.parent_id].name}/{t.name}" for t in hits if t.parent_id in sections
        )
        raise PluginError(
            ErrorCode.INVALID_INPUT, f"My Tag {name!r} is in more than one section: {options}"
        )
    return hits[0] if hits else None


@dataclass(frozen=True)
class TagAdds:
    """My Tags to add, resolved: existing IDs, or "new:<name>" refs for new tags."""

    refs: list[tuple[str, str]]  # (ref, display name)
    new_tags: list[str]
    section_id: str | None  # existing section for new tags
    new_section: str | None  # section to create for new tags
    warnings: list[str]


def resolve_adds(
    names: list[str],
    tags: list[MyTagRow],
    sections: dict[str, MyTagRow],
    create_missing_in: str | None,
) -> TagAdds:
    """Resolve tag names to add; unknown ones are created in `create_missing_in`."""
    known = ", ".join(sorted({t.name for t in tags})[:40])
    refs: list[tuple[str, str]] = []
    new_tags: list[str] = []
    for name in names:
        tag = _resolve(name, tags, sections)
        if tag is not None:
            refs.append((tag.id, tag.name))
        elif create_missing_in is not None and create_missing_in.strip():
            new_tags.append(name.strip())
            refs.append((f"new:{name.strip()}", name.strip()))
        else:
            raise PluginError(
                ErrorCode.INVALID_INPUT,
                f"unknown My Tag {name!r}. Known tags: {known}. "
                "Pass create_missing_in with a section name to create it",
            )
    section_id: str | None = None
    new_section: str | None = None
    warnings: list[str] = []
    if new_tags:
        assert create_missing_in is not None
        match = [s for s in sections.values() if normalise(s.name) == normalise(create_missing_in)]
        if match:
            section_id = match[0].id
            warnings.append(f"New My Tag(s) in {match[0].name}: {', '.join(new_tags)}")
        else:
            new_section = create_missing_in.strip()
            warnings.append(
                f"New section {new_section!r} with new My Tag(s): {', '.join(new_tags)}"
            )
    return TagAdds(refs, new_tags, section_id, new_section, warnings)


def plan_my_tags(
    rt: Runtime,
    add: list[str] | None = None,
    remove: list[str] | None = None,
    track_ids: list[str] | None = None,
    query: TrackQuery | None = None,
    create_missing_in: str | None = None,
) -> Plan:
    add, remove = list(dict.fromkeys(add or [])), list(dict.fromkeys(remove or []))
    if not add and not remove:
        raise PluginError(ErrorCode.INVALID_INPUT, "give tags to add, remove, or both")
    if {normalise(a) for a in add} & {normalise(r) for r in remove}:
        raise PluginError(ErrorCode.INVALID_INPUT, "a tag can't be both added and removed")
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    ids = resolve_track_ids(rt, track_ids, query)
    db = lib.db()
    rows = my_tag_rows(db)
    sections = {r.id: r for r in rows if r.is_section}
    tags = [r for r in rows if not r.is_section]
    known = ", ".join(sorted({t.name for t in tags})[:40])
    adds_ = resolve_adds(add, tags, sections, create_missing_in)
    add_refs = adds_.refs
    new_tags = adds_.new_tags
    remove_refs: list[tuple[str, str]] = []
    for name in remove:
        tag = _resolve(name, tags, sections)
        if tag is None:
            raise PluginError(ErrorCode.INVALID_INPUT, f"unknown My Tag {name!r}. Known: {known}")
        remove_refs.append((tag.id, tag.name))

    section_id, new_section = adds_.section_id, adds_.new_section
    warnings: list[str] = list(adds_.warnings)
    current = song_tags(db, ids)
    names = {t.id: t.name for t in tags}
    adds: dict[str, list[str]] = {}
    removes: dict[str, list[str]] = {}
    changes: list[Change] = []
    skipped: list[Skip] = []
    for tid in ids:
        have = current.get(tid, set())
        plus = [ref for ref, _ in add_refs if ref not in have]
        minus = [ref for ref, _ in remove_refs if ref in have]
        if not plus and not minus:
            skipped.append(Skip(track_id=tid, reason="no_change"))
            continue
        if plus:
            adds[tid] = plus
        if minus:
            removes[tid] = minus
        before = sorted(names.get(x, x) for x in have)
        shown = dict(add_refs)
        after = sorted({names.get(x, x) for x in have if x not in minus} | {shown[r] for r in plus})
        changes.append(
            Change(
                track_id=tid,
                label=label(idx.by_id.get(tid), tid),
                field="My Tags",
                before=before,
                after=after,
            )
        )
    parts = []
    if add_refs:
        parts.append("add " + ", ".join(n for _, n in add_refs))
    if remove_refs:
        parts.append("remove " + ", ".join(n for _, n in remove_refs))
    if not changes:
        warnings.append("Nothing to change: every track already has these tags as asked.")
    return register_plan(
        rt,
        lib,
        state,
        kind="my_tags",
        summary=f"My Tags: {' and '.join(parts)} on {len(changes)} track(s)",
        changes=changes,
        affected_count=len(changes),
        engine="prb",
        run=lambda db: Outcome(
            writes_prb.apply_my_tags(db, adds, removes, new_section, new_tags, section_id)
        ),
        skipped=skipped,
        warnings=warnings,
    )
