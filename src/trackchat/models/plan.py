"""Plans, apply results, backups and change history (spec §7.3, §8.4)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from trackchat.models.steps import STEPS_DOC

PlanKind = Literal[
    "track_edit",
    "my_tags",
    "playlist",
    "relink",
    "remove",
    "import",
    "convert",
    "restore",
    "cues",
    "merge",
    "upgrade",
]


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_id: str | None = None
    label: str  # "Artist - Title" or a playlist path
    field: str
    before: Any = None
    after: Any = None


class Skip(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_id: str | None = None
    reason: str  # an RBE SkipReason value or a plugin reason


class Plan(BaseModel):
    """A preview. Nothing is written until apply_plan(token) (D-08, FR-50, FR-51)."""

    model_config = ConfigDict(extra="forbid")

    token: str
    kind: PlanKind
    summary: str
    affected_count: int
    #: The first page_size changes; the full list is kept by the server.
    changes: list[Change]
    changes_total: int
    skipped: list[Skip]
    warnings: list[str]
    needs_count_confirmation: bool
    needs_file_delete_confirmation: bool
    backs_up_share_files: bool
    writes_enabled: bool
    expires_at: datetime


class ApplyResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    applied: int
    skipped: list[Skip]
    backup_id: str
    change_id: str
    warnings: list[str]
    steps: list[str] = Field(default_factory=list, description=STEPS_DOC)


class BackupInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backup_id: str
    created_at: datetime
    reason: str
    summary: str
    size: int
    files: list[str]


class BackupList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backups: list[BackupInfo]


class ChangeEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change_id: str
    at: datetime
    kind: PlanKind
    summary: str
    affected_count: int
    backup_id: str


class ChangeList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    offset: int
    changes: list[ChangeEntry]
