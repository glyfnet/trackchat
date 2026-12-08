"""History session lookup and the played_since filters (FR-81)."""

from __future__ import annotations

from datetime import date

import pytest

from trackchat.core import filter as core_filter
from trackchat.core.track import IndexedTrack
from trackchat.errors import PluginError
from trackchat.library.reads import HistoryRow
from trackchat.models.query import TrackQuery
from trackchat.tools.history import resolve_session


def row(id: str, name: str, d: date | None, folder: bool = False) -> HistoryRow:
    return HistoryRow(id=id, name=name, parent_id="root", is_folder=folder, created=d, seq=0)


ROWS = [
    row("1", "HISTORY 2026-11-16", date(2026, 11, 16)),
    row("2", "HISTORY 2026-11-23", date(2026, 11, 23)),
    row("3", "Friday", date(2026, 11, 23)),
    row("9", "2026", date(2026, 1, 1), folder=True),
]


def test_resolve_by_id_name_and_date() -> None:
    assert resolve_session(ROWS, "2").id == "2"
    assert resolve_session(ROWS, "Friday").id == "3"
    assert resolve_session(ROWS, "2026-11-16").id == "1"
    with pytest.raises(PluginError, match="2 sessions"):
        resolve_session(ROWS, "2026-11-23")
    with pytest.raises(PluginError):
        resolve_session(ROWS, "9")  # folders are not sessions


def test_played_filters() -> None:
    tracks = [IndexedTrack(id=str(i), title=str(i)).with_search_fields() for i in range(4)]
    recent = frozenset({"1", "2"})
    got = core_filter.search(
        tracks, TrackQuery(played_since=date(2026, 1, 1)), core_filter.Resolved(None, recent)
    )
    assert [t.id for t in got] == ["1", "2"]
    got = core_filter.search(
        tracks,
        TrackQuery(not_played_since=date(2026, 1, 1)),
        core_filter.Resolved(None, None, recent),
    )
    assert [t.id for t in got] == ["0", "3"]
