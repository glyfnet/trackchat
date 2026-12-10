"""`list_values` output (spec §8.1, FR-87)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class ValueCount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str
    count: int


class ValueList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    #: Distinct values after `contains`, before paging.
    total: int
    offset: int
    values: list[ValueCount]
    #: When `contains` matched nothing: values spelled like it, closest first.
    suggestions: list[ValueCount] = []
    scope_echo: dict[str, Any] | None = None
