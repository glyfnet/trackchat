"""In-process plan store: token -> stored plan (spec §10.1).

Lost on restart by design: after a restart Claude must plan again.
"""

from __future__ import annotations

import secrets
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.models.plan import Change, Plan, PlanKind, Skip

MAX_PLANS = 20

#: How a plan is executed (spec §10.2 step 8).
Engine = Literal["prb", "rbe", "restore"]


@dataclass(frozen=True)
class Outcome:
    applied: int
    skipped: list[Skip] = field(default_factory=list)


@dataclass
class StoredPlan:
    plan: Plan
    fingerprint: Any
    engine: Engine
    #: Runs on the write handle (a Rekordbox6Database); for "restore", gets the Runtime.
    execute: Callable[[Any], Outcome]
    all_changes: list[Change]
    created_at: datetime
    #: Files under share/ to back up first (D-19), as absolute paths.
    share_files: list[str] = field(default_factory=list)
    #: For engine "restore": the backup to put back.
    restore_backup_id: str | None = None


def new_token() -> str:
    return secrets.token_urlsafe(16)


def now() -> datetime:
    return datetime.now(UTC)


class PlanStore:
    def __init__(self, max_plans: int = MAX_PLANS) -> None:
        self._plans: OrderedDict[str, StoredPlan] = OrderedDict()
        self._max = max_plans
        self._lock = threading.Lock()

    def add(self, stored: StoredPlan) -> None:
        with self._lock:
            self._plans[stored.plan.token] = stored
            while len(self._plans) > self._max:
                self._plans.popitem(last=False)

    def get(self, token: str) -> StoredPlan:
        with self._lock:
            stored = self._plans.get(token)
        if stored is None:
            raise PluginError(
                ErrorCode.PLAN_NOT_FOUND,
                "no plan with that token (plans are lost when the server restarts); plan again",
            )
        if now() >= stored.plan.expires_at:
            self.discard(token)
            raise PluginError(ErrorCode.PLAN_EXPIRED, "the plan has expired; plan again")
        return stored

    def discard(self, token: str) -> None:
        with self._lock:
            self._plans.pop(token, None)

    def __len__(self) -> int:
        return len(self._plans)


def make_plan(
    *,
    kind: PlanKind,
    summary: str,
    changes: list[Change],
    affected_count: int,
    page_size: int,
    ttl_minutes: int,
    bulk_threshold: int,
    writes_enabled: bool,
    skipped: list[Skip] | None = None,
    warnings: list[str] | None = None,
    needs_file_delete_confirmation: bool = False,
    backs_up_share_files: bool = False,
) -> Plan:
    return Plan(
        token=new_token(),
        kind=kind,
        summary=summary,
        affected_count=affected_count,
        changes=changes[:page_size],
        changes_total=len(changes),
        skipped=list(skipped or [])[:page_size],
        warnings=list(warnings or []),
        needs_count_confirmation=affected_count > bulk_threshold,
        needs_file_delete_confirmation=needs_file_delete_confirmation,
        backs_up_share_files=backs_up_share_files,
        writes_enabled=writes_enabled,
        expires_at=now() + timedelta(minutes=ttl_minutes),
    )
