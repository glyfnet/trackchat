"""Smart-playlist conditions: validate, convert to and from stored values (spec §8.3). Pure.

The operator table is a copy of pyrekordbox's `VALID_OPS` (survey, "Smart
lists"); `tests/integration/test_upstream_contract.py` checks they agree.
Stored values follow what Rekordbox writes: BPM x100 with unit "0", My Tag
IDs as signed 32-bit integers, colours as `ColorID`, keys in the library's
own `ScaleName` spelling.
"""

from __future__ import annotations

import calendar
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from claude_rekordbox.errors import ErrorCode, PluginError

#: Operator name -> pyrekordbox `Operator` value.
OPERATORS: dict[str, int] = {
    "equal": 1,
    "not_equal": 2,
    "greater": 3,
    "less": 4,
    "in_range": 5,
    "in_last": 6,
    "not_in_last": 7,
    "contains": 8,
    "not_contains": 9,
    "starts_with": 10,
    "ends_with": 11,
}
OPERATOR_NAMES = {v: k for k, v in OPERATORS.items()}
LOGICAL_ALL, LOGICAL_ANY = 1, 2
IN_LAST_OPS = (6, 7)

_STR = ("equal", "not_equal", "contains", "not_contains", "starts_with", "ends_with")
_NUM = ("equal", "not_equal", "greater", "less", "in_range")
_DATE = (*_NUM, "in_last", "not_in_last")

#: Property -> allowed operators. `mixName` is left out: pyrekordbox can't map it.
VALID_OPS: dict[str, tuple[str, ...]] = {
    "artist": _STR,
    "album": _STR,
    "albumArtist": _STR,
    "originalArtist": _STR,
    "bpm": _NUM,
    "grouping": ("equal", "not_equal"),
    "comments": _STR,
    "producer": _STR,
    "stockDate": _DATE,
    "dateCreated": _DATE,
    "counter": _NUM,
    "fileName": _STR,
    "genre": _STR,
    "key": _STR,
    "label": _STR,
    "myTag": ("contains", "not_contains"),
    "rating": _NUM,
    "dateReleased": _DATE,
    "remixedBy": _STR,
    "duration": _NUM,
    "name": _STR,
    "year": _NUM,
}
DATE_PROPERTIES = ("stockDate", "dateCreated", "dateReleased")
#: Date property -> djmdContent column (pyrekordbox's PROPERTY_COLUMN_MAP).
DATE_COLUMNS = {
    "stockDate": "StockDate",
    "dateCreated": "created_at",
    "dateReleased": "ReleaseDate",
}
_INT_PROPERTIES = ("counter", "rating", "duration", "year")
#: Units pyrekordbox evaluates; Rekordbox is only confirmed to write "month" (Q-15).
UNITS = ("day", "month")


@dataclass(frozen=True)
class Raw:
    """One condition as stored in the SmartList XML."""

    property: str
    operator: int
    value_left: str
    value_right: str = ""
    unit: str = ""


@dataclass(frozen=True)
class Lookups:
    """Library values the conversion needs, gathered by the caller."""

    my_tag_ids: dict[str, str]  # normalised name -> ID
    my_tag_names: dict[str, str]  # ID -> name
    colour_ids: dict[str, str]  # normalised name -> ColorID
    colour_names: dict[str, str]  # ColorID -> name
    key_spelling: Callable[[str], str | None]  # "8A"/"Am" -> stored ScaleName, or None


def _bad(msg: str) -> PluginError:
    return PluginError(ErrorCode.INVALID_INPUT, msg)


def signed32(n: int) -> int:
    return n - 2**32 if n >= 2**31 else n


def unsigned32(n: int) -> int:
    return n + 2**32 if n < 0 else n


def _date(value: str, prop: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise _bad(f"{prop} needs a date as YYYY-MM-DD, not {value!r}") from None


def _number(value: str, prop: str) -> float:
    try:
        return float(value)
    except ValueError:
        raise _bad(f"{prop} needs a number, not {value!r}") from None


def _one(prop: str, value: str, lk: Lookups, norm: Callable[[str], str]) -> str:
    if prop == "bpm":
        return str(round(_number(value, prop) * 100))
    if prop in _INT_PROPERTIES:
        n = _number(value, prop)
        if n != int(n):
            raise _bad(f"{prop} needs a whole number, not {value!r}")
        return str(int(n))
    if prop in DATE_PROPERTIES:
        return _date(value, prop)
    if prop == "myTag":
        tid = lk.my_tag_ids.get(norm(value))
        if tid is None:
            raise _bad(f"unknown My Tag {value!r}; list_my_tags shows them")
        return str(signed32(int(tid)))
    if prop == "grouping":
        cid = lk.colour_ids.get(norm(value))
        if cid is None:
            raise _bad(f"unknown colour {value!r}; colours: {', '.join(lk.colour_names.values())}")
        return cid
    if prop == "key":
        return lk.key_spelling(value) or value
    return value


def to_raw(
    prop: str,
    operator: str,
    value: str,
    value2: str | None,
    unit: str | None,
    lk: Lookups,
    norm: Callable[[str], str],
) -> Raw:
    """Validate one user condition and convert it to stored values."""
    if prop not in VALID_OPS:
        raise _bad(f"unknown property {prop!r}; properties: {', '.join(VALID_OPS)}")
    if operator not in VALID_OPS[prop]:
        raise _bad(f"{prop} takes the operators: {', '.join(VALID_OPS[prop])}")
    op = OPERATORS[operator]
    if op in IN_LAST_OPS:
        if unit not in UNITS:
            raise _bad(f"{operator} needs unit, one of: {', '.join(UNITS)}")
        n = _number(value, prop)
        if n != int(n) or n < 1:
            raise _bad(f"{operator} needs a whole number of {unit}s")
        return Raw(prop, op, str(int(n)), "", unit)
    if unit is not None:
        raise _bad("unit is only for in_last and not_in_last")
    right = ""
    if op == OPERATORS["in_range"]:
        if value2 is None:
            raise _bad("in_range needs value2")
        right = _one(prop, value2, lk, norm)
    elif value2 is not None:
        raise _bad("value2 is only for in_range")
    left = _one(prop, value, lk, norm)
    return Raw(prop, op, left, right, "0" if prop == "bpm" else "")


def _back(prop: str, value: str, lk: Lookups) -> str:
    if value == "":
        return value
    try:
        if prop == "bpm":
            return f"{int(value) / 100:g}"
        if prop == "myTag":
            tid = str(unsigned32(int(value)))
            return lk.my_tag_names.get(tid, tid)
    except ValueError:
        return value
    if prop == "grouping":
        return lk.colour_names.get(value, value)
    return value


def describe(raw: Raw, lk: Lookups) -> dict[str, str]:
    """A stored condition in the form `create_smart` accepts."""
    out = {
        "property": raw.property,
        "operator": OPERATOR_NAMES.get(raw.operator, str(raw.operator)),
        "value": raw.value_left
        if raw.operator in IN_LAST_OPS
        else _back(raw.property, raw.value_left, lk),
    }
    if raw.operator == OPERATORS["in_range"]:
        out["value2"] = _back(raw.property, raw.value_right, lk)
    if raw.operator in IN_LAST_OPS:
        out["unit"] = raw.unit
    return out


def months_ago(today: date, n: int) -> date:
    """`today` minus n calendar months, clamped to the month's last day."""
    total = today.year * 12 + today.month - 1 - n
    year, month = divmod(total, 12)
    day = min(today.day, calendar.monthrange(year, month + 1)[1])
    return date(year, month + 1, day)


def in_last(value: date | None, today: date, n: int, unit: str, negate: bool) -> bool:
    """IN_LAST: on or after the cut-off; NOT_IN_LAST: before it. No date never matches."""
    if value is None:
        return False
    if unit == "day":
        cutoff = date.fromordinal(today.toordinal() - n)
    elif unit == "month":
        cutoff = months_ago(today, n)
    else:
        raise _bad(f"unknown in_last unit {unit!r}")
    return value < cutoff if negate else value >= cutoff
