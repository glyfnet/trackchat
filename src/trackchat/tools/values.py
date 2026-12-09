"""`list_values` (spec §8.1, FR-87): the spellings a library really uses."""

from __future__ import annotations

from trackchat.core import values as core_values
from trackchat.errors import ErrorCode, PluginError
from trackchat.models.query import TrackQuery
from trackchat.models.values import ValueCount, ValueList
from trackchat.runtime import Runtime
from trackchat.tools.health import _scoped
from trackchat.tools.search import _echo

MAX_LIMIT = 200


def list_values(
    rt: Runtime,
    field: core_values.ValueField,
    contains: str | None = None,
    scope: TrackQuery | None = None,
    sort: core_values.ValueSort = "count",
    offset: int = 0,
    limit: int = 100,
    exact_spelling: bool = False,
) -> ValueList:
    if not 1 <= limit <= MAX_LIMIT or offset < 0:
        raise PluginError(
            ErrorCode.INVALID_INPUT, f"limit must be 1-{MAX_LIMIT} and offset at least 0"
        )
    lib = rt.library(rt.load_config())
    idx = lib.index()
    tracks = _scoped(lib, idx, scope)
    known = idx.my_tag_names if field == "my_tag" and scope is None else ()
    counts = core_values.count_values(tracks, field, known, exact_spelling)
    hits = core_values.containing(counts, contains) if contains else counts
    rows = core_values.ordered(hits, sort)
    suggested = core_values.suggestions(counts, contains) if contains and not hits else []
    return ValueList(
        field=field,
        total=len(rows),
        offset=offset,
        values=[ValueCount(value=v, count=n) for v, n in rows[offset : offset + limit]],
        suggestions=[ValueCount(value=v, count=n) for v, n in suggested],
        scope_echo=_echo(scope, 1) if scope is not None else None,
    )
