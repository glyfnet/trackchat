"""core/smart.py: condition validation and conversion, IN_LAST dates (spec §8.3)."""

from __future__ import annotations

from datetime import date

import pytest

from claude_rekordbox.core.smart import (
    Lookups,
    Raw,
    describe,
    in_last,
    months_ago,
    signed32,
    to_raw,
    unsigned32,
)
from claude_rekordbox.core.track import normalise
from claude_rekordbox.errors import ErrorCode, PluginError

LK = Lookups(
    my_tag_ids={"warmup": "3457673053", "peak": "12"},
    my_tag_names={"3457673053": "Warmup", "12": "Peak"},
    colour_ids={"red": "2", "aqua": "6"},
    colour_names={"2": "Red", "6": "Aqua"},
    key_spelling=lambda v: {"8A": "Am", "Am": "Am"}.get(v),
)


def raw(prop: str, op: str, value: str, value2: str | None = None, unit: str | None = None) -> Raw:
    return to_raw(prop, op, value, value2, unit, LK, normalise)


def test_bpm_is_times_100_with_unit_zero() -> None:
    assert raw("bpm", "in_range", "120", "121.5") == Raw("bpm", 5, "12000", "12150", "0")


def test_my_tag_is_signed_id() -> None:
    assert raw("myTag", "contains", "warmup") == Raw("myTag", 8, "-837294243", "", "")
    assert raw("myTag", "not_contains", "Peak").value_left == "12"


def test_colour_key_and_text() -> None:
    assert raw("grouping", "equal", "Aqua").value_left == "6"
    assert raw("key", "equal", "8A").value_left == "Am"
    assert raw("key", "contains", "m").value_left == "m"  # not a key: kept as written
    assert raw("genre", "contains", "House") == Raw("genre", 8, "House", "", "")


def test_dates_and_in_last() -> None:
    assert raw("stockDate", "greater", "2026-01-05").value_left == "2026-01-05"
    assert raw("stockDate", "in_last", "3", unit="month") == Raw("stockDate", 6, "3", "", "month")
    assert raw("dateCreated", "not_in_last", "7", unit="day").operator == 7


@pytest.mark.parametrize(
    ("args", "fragment"),
    [
        (("bpm", "contains", "120"), "operators"),
        (("mixName", "contains", "x"), "unknown property"),
        (("bpm", "in_range", "120"), "value2"),
        (("bpm", "equal", "120", "130"), "only for in_range"),
        (("bpm", "equal", "fast"), "number"),
        (("rating", "equal", "3.5"), "whole number"),
        (("stockDate", "greater", "05/01/2026"), "YYYY-MM-DD"),
        (("stockDate", "in_last", "3"), "unit"),
        (("stockDate", "in_last", "3", None, "week"), "unit"),
        (("stockDate", "in_last", "0", None, "day"), "whole number"),
        (("genre", "contains", "x", None, "day"), "only for in_last"),
        (("myTag", "contains", "nope"), "unknown My Tag"),
        (("grouping", "equal", "Mauve"), "unknown colour"),
    ],
)
def test_invalid(args: tuple[str, ...], fragment: str) -> None:
    with pytest.raises(PluginError) as e:
        raw(*args)  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT and fragment in e.value.message


@pytest.mark.parametrize(
    "condition",
    [
        ("bpm", "in_range", "120", "121.5", None),
        ("myTag", "contains", "Warmup", None, None),
        ("grouping", "not_equal", "Red", None, None),
        ("stockDate", "in_last", "3", None, "month"),
        ("name", "starts_with", "Intro", None, None),
    ],
)
def test_describe_round_trips(condition: tuple[str, str, str, str | None, str | None]) -> None:
    r = raw(*condition)
    d = describe(r, LK)
    assert raw(d["property"], d["operator"], d["value"], d.get("value2"), d.get("unit")) == r


def test_signed32() -> None:
    assert signed32(3457673053) == -837294243 and unsigned32(-837294243) == 3457673053
    assert signed32(12) == 12 and unsigned32(12) == 12


def test_months_ago_clamps() -> None:
    assert months_ago(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert months_ago(date(2026, 1, 15), 2) == date(2025, 11, 15)
    assert months_ago(date(2026, 12, 8), 12) == date(2025, 12, 8)


def test_in_last() -> None:
    today = date(2026, 12, 8)
    assert in_last(date(2026, 12, 1), today, 7, "day", False)
    assert not in_last(date(2026, 11, 30), today, 7, "day", False)
    assert in_last(date(2026, 11, 30), today, 7, "day", True)
    assert in_last(date(2026, 9, 8), today, 3, "month", False)
    assert not in_last(date(2026, 9, 7), today, 3, "month", False)
    assert not in_last(None, today, 3, "month", False)
    assert not in_last(None, today, 3, "month", True)
    with pytest.raises(PluginError):
        in_last(today, today, 1, "week", False)
