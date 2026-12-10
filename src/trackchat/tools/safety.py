"""`apply_plan`, `plan_restore`, `list_backups`, `list_changes` (spec §8.4, §10, FR-50 to FR-56).

`apply_plan` is the only code path that writes to the library, and it writes
only after the user clicks Apply in a window outside the chat (FR-109, D-38).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from trackchat import dialogs
from trackchat.config import ConfigState
from trackchat.dialogs import Answer
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import processes
from trackchat.library.session import Library
from trackchat.library.writes import execute, map_upstream, rbe_lock
from trackchat.models.plan import (
    ApplyResult,
    BackupList,
    Change,
    ChangeEntry,
    ChangeList,
    Plan,
    PlanKind,
    Skip,
)
from trackchat.progress import step
from trackchat.runtime import Runtime
from trackchat.safety import approval, backup, changelog
from trackchat.safety.lock import plugin_lock
from trackchat.safety.plans import Engine, Outcome, StoredPlan, make_plan, new_token, now

log = logging.getLogger(__name__)

#: Asks the user to approve a stored plan (tests replace it).
approve: Callable[[StoredPlan], Answer] = approval.ask

NOT_APPROVED = {
    "no": "The user chose Cancel in the TrackChat window, so nothing was changed. Don't apply "
    "it again unless they ask; plan again if they want something different.",
    "timeout": "Nobody answered the TrackChat window within {s} seconds, so nothing was "
    "changed. Ask the user to look for the window, then call apply_plan again if they want.",
    "unavailable": "This computer can't show TrackChat's approval window, so nothing was "
    "changed: every change needs the user's click there (D-38).",
}

AGENT_WARNING = (
    "rekordboxAgent (Rekordbox's background sync agent) is running. It is not known whether "
    "it writes to the library while Rekordbox is closed (Q-14)."
)


def register_plan(
    rt: Runtime,
    lib: Library,
    state: ConfigState,
    *,
    kind: PlanKind,
    summary: str,
    changes: list[Change],
    affected_count: int,
    engine: Engine,
    run: Callable[[Any], Outcome],
    skipped: list[Skip] | None = None,
    warnings: list[str] | None = None,
    needs_file_delete_confirmation: bool = False,
    share_files: list[str] | None = None,
    restore_backup_id: str | None = None,
) -> Plan:
    """Store a plan with the library fingerprint it was made against (D-08)."""
    cfg = state.config
    plan = make_plan(
        kind=kind,
        summary=summary,
        changes=changes,
        affected_count=affected_count,
        page_size=cfg.page_size,
        ttl_minutes=cfg.plan_ttl_minutes,
        bulk_threshold=cfg.bulk_threshold,
        writes_enabled=state.writes_enabled,
        skipped=skipped,
        warnings=warnings,
        needs_file_delete_confirmation=needs_file_delete_confirmation,
        backs_up_share_files=bool(share_files),
    )
    rt.plans.add(
        StoredPlan(
            plan=plan,
            fingerprint=lib.fingerprint(),
            engine=engine,
            execute=run,
            all_changes=changes,
            created_at=now(),
            share_files=list(share_files or []),
            restore_backup_id=restore_backup_id,
        )
    )
    return plan


def _check_confirmations(plan: Plan, confirm_count: int | None, confirm_delete: bool) -> None:
    if plan.needs_count_confirmation and confirm_count != plan.affected_count:
        raise PluginError(
            ErrorCode.CONFIRMATION_REQUIRED,
            f"this changes {plan.affected_count} tracks: ask the user to confirm the number, "
            f"then call apply_plan with confirm_count={plan.affected_count}",
        )
    if plan.needs_file_delete_confirmation and not confirm_delete:
        raise PluginError(
            ErrorCode.CONFIRMATION_REQUIRED,
            "this deletes audio files: ask the user, then pass confirm_delete_files=true",
        )


def _restore(rt: Runtime, lib: Library, target: str, pre_backup: str) -> Outcome:
    """Spec §10.3: put the backup back, check it opens, roll back if it does not."""
    db_path, unlock = lib.path, lib.unlock
    db_dir = db_path.parent
    lib.close()
    backup.restore_files(rt.data_dir, target, db_dir)
    check = Library(db_path, unlock=unlock)
    try:
        info = check.info()
        if info.schema_issues:
            raise PluginError(ErrorCode.UNSUPPORTED_SCHEMA, "; ".join(info.schema_issues))
    except PluginError as exc:
        check.close()
        backup.restore_files(rt.data_dir, pre_backup, db_dir)
        raise PluginError(
            ErrorCode.WRITE_FAILED,
            f"the restored library did not open ({exc.message}); put back the state from "
            f"before the restore (backup {pre_backup})",
        ) from exc
    check.close()
    return Outcome(applied=len(backup.load_meta(rt.data_dir, target)["files"]))


def apply_plan(
    rt: Runtime, token: str, confirm_count: int | None = None, confirm_delete_files: bool = False
) -> ApplyResult:
    """The ten steps of spec §10.2."""
    stored = rt.plans.get(token)  # 1: PLAN_NOT_FOUND / PLAN_EXPIRED
    plan = stored.plan
    state = rt.load_config()
    if not state.writes_enabled:  # 2 (FR-03)
        why = f" ({state.problem})" if state.problem else ""
        raise PluginError(
            ErrorCode.WRITES_DISABLED,
            f"writes are off{why}. Ask the user whether to turn them on: enable_writes asks "
            "them in a dialog on their computer, or they can run `trackchat writes on`",
        )
    lib = rt.library(state)
    info = lib.info()
    if info.schema_issues:
        raise PluginError(ErrorCode.UNSUPPORTED_SCHEMA, "; ".join(info.schema_issues[:10]))
    if processes.rekordbox_running():  # 3 (FR-52)
        raise PluginError(ErrorCode.REKORDBOX_RUNNING, "Rekordbox is running; close it first")
    if lib.fingerprint() != stored.fingerprint:  # 4 (FR-51)
        rt.plans.discard(token)
        raise PluginError(
            ErrorCode.PLAN_STALE, "the library changed since this plan was made; plan again"
        )
    _check_confirmations(plan, confirm_count, confirm_delete_files)  # 5 (FR-55, FR-43)
    step("Checked: writes are on, Rekordbox is closed, the library is unchanged since the plan")
    step("Waiting for the user to approve the change in the TrackChat window")
    answer = approve(stored)  # 5a (FR-109, D-38)
    if answer != "yes":
        raise PluginError(
            ErrorCode.CONFIRMATION_REQUIRED,
            NOT_APPROVED[answer].format(s=dialogs.TIMEOUT_S),
        )
    step("The user approved it in the TrackChat window")
    warnings = list(plan.warnings)
    if processes.agent_running():
        warnings.append(AGENT_WARNING)  # D-22

    db_path, db_dir = lib.path, lib.path.parent
    with plugin_lock(rt.data_dir), rbe_lock(db_dir):  # 6 (NFR-08, D-18)
        reason = "pre-restore" if stored.engine == "restore" else plan.kind.replace("_", "-")
        backup_id = backup.create_backup(  # 7 (FR-53, D-10, D-19)
            rt.data_dir,
            db_dir,
            reason=reason,
            summary=plan.summary,
            db_version=info.db_version,
            local_usn=info.local_usn,
            share_files=stored.share_files,
        )
        if lib.fingerprint() != stored.fingerprint:
            backup.discard_backup(rt.data_dir, backup_id)
            rt.plans.discard(token)
            raise PluginError(ErrorCode.PLAN_STALE, "the library changed during the backup")
        backup.prune(rt.data_dir, state.config.backup_keep)

        try:  # 8
            if stored.engine == "restore":
                assert stored.restore_backup_id is not None
                step(f"Restoring backup {stored.restore_backup_id}")
                outcome = _restore(rt, lib, stored.restore_backup_id, backup_id)
                step("Restored; the library opens")
            else:
                lib.close()  # no read connection open while writing (Windows)
                step(f"Writing: {plan.summary}")
                outcome = execute(
                    db_path, unlock=lib.unlock, engine=stored.engine, run=stored.execute
                )
                skipped = f", {len(outcome.skipped)} skipped" if outcome.skipped else ""
                step(f"Wrote {outcome.applied} change(s){skipped} and saved the library")
        except Exception as exc:  # 9
            mapped = map_upstream(exc)
            if mapped is None or mapped.code not in (
                ErrorCode.REKORDBOX_RUNNING,
                ErrorCode.LOCKED,
            ):
                log.exception("apply failed")
                detail = mapped.message if mapped else f"{type(exc).__name__}: {exc}"
                mapped = PluginError(
                    ErrorCode.WRITE_FAILED,
                    f"{detail}. A backup was taken first: restore it with "
                    f'plan_restore(backup_id="{backup_id}")',
                )
            raise mapped from exc
        finally:
            lib.close()  # 10: the next read reopens and rebuilds the index

    change_id = new_token()
    entry = ChangeEntry(
        change_id=change_id,
        at=now(),
        kind=plan.kind,
        summary=plan.summary,
        affected_count=plan.affected_count,
        backup_id=backup_id,
    )
    changelog.append(
        rt.data_dir,
        entry,
        {
            "applied": outcome.applied,
            "changes": [c.model_dump(mode="json") for c in stored.all_changes],
            "skipped": [s.model_dump() for s in outcome.skipped],
        },
    )
    rt.plans.discard(token)
    step(f"Logged as change {change_id}; undo with plan_restore(backup_id={backup_id!r})")
    return ApplyResult(
        applied=outcome.applied,
        skipped=outcome.skipped,
        backup_id=backup_id,
        change_id=change_id,
        warnings=warnings,
    )


def plan_restore(rt: Runtime, backup_id: str) -> Plan:
    state = rt.load_config()
    lib = rt.library(state)
    info = lib.info()
    meta = backup.load_meta(rt.data_dir, backup_id)
    files = sorted(meta["files"]) + list(meta.get("share_files", []))
    warnings = [
        "Restoring replaces the whole library state (tracks, playlists, tags) with this "
        "backup. Changes made after it, in Rekordbox or here, are lost. The current state "
        "is backed up first.",
    ]
    if meta.get("db_version") != info.db_version:
        warnings.append(
            f"The backup was taken with database version {meta.get('db_version')}; the "
            f"library is now version {info.db_version} (Rekordbox was updated since)."
        )
    changes = [
        Change(label=name, field="file", before="current", after=backup_id) for name in files
    ]
    if not any(n.startswith("master.db-") for n in meta["files"]):
        live_wal = [n for n in backup.WAL_FILES if (Path(info.db_path).parent / n).exists()]
        changes += [
            Change(label=n, field="file", before="current", after="deleted") for n in live_wal
        ]
    return register_plan(
        rt,
        lib,
        state,
        kind="restore",
        summary=f"Restore the library from backup {backup_id} ({meta.get('reason')}, "
        f"{meta.get('created_at')})",
        changes=changes,
        affected_count=len(files),
        engine="restore",
        run=lambda _: Outcome(applied=0),
        warnings=warnings,
        restore_backup_id=backup_id,
    )


def list_backups(rt: Runtime) -> BackupList:
    return BackupList(backups=backup.list_backups(rt.data_dir))


def list_changes(rt: Runtime, offset: int = 0, limit: int = 50) -> ChangeList:
    entries = changelog.read(rt.data_dir)
    limit = max(1, min(limit, rt.load_config().config.page_size))
    return ChangeList(total=len(entries), offset=offset, changes=entries[offset : offset + limit])
