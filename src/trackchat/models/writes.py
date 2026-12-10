"""`enable_writes` / `disable_writes` output (spec §8.4, D-28)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

WritesOutcome = Literal["enabled", "disabled", "unchanged", "declined", "timed_out", "unavailable"]


class WritesResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    writes_enabled: bool
    outcome: WritesOutcome
    config_path: str
    #: What to tell the user.
    message: str
