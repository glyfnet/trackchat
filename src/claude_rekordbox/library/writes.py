"""The write handle and upstream error mapping (spec §6.1, §6.4, §7.4, §10.2 step 8).

Every write opens a fresh Rekordbox6Database, runs one plan, and closes it.
pyrekordbox's change tracker is process-global, so it is cleared before
and trimmed after every write (D-17).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from filelock import Timeout
from pyrekordbox import Rekordbox6Database
from pyrekordbox.db6.registry import RekordboxAgentRegistry
from rekordbox_edit.errors import (
    ConvertAborted,
    DatabaseBusyError,
    DependencyMissingError,
    InputError,
    RekordboxRunningError,
)
from rekordbox_edit.locking import database_lock

from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.safety.plans import Engine, Outcome

RBE_LOCK_TIMEOUT_S = 5.0


def clear_tracker() -> None:
    RekordboxAgentRegistry.clear_buffer()
    RekordboxAgentRegistry.__update_history__.clear()


@contextmanager
def write_handle(db_path: Path, *, unlock: bool) -> Iterator[Rekordbox6Database]:
    clear_tracker()
    db = Rekordbox6Database(path=db_path, unlock=unlock)
    try:
        yield db
    finally:
        try:
            db.close()
        finally:
            db.engine.dispose()
            clear_tracker()


def map_upstream(exc: BaseException) -> PluginError | None:
    """Translate an upstream exception into our code, or None if it is unexpected."""
    if isinstance(exc, PluginError):
        return exc
    if isinstance(exc, RekordboxRunningError) or (
        isinstance(exc, RuntimeError) and "rekordbox is running" in str(exc).lower()
    ):
        return PluginError(ErrorCode.REKORDBOX_RUNNING, "Rekordbox is running; close it first")
    if isinstance(exc, DatabaseBusyError | Timeout):
        return PluginError(ErrorCode.LOCKED, str(exc))
    if isinstance(exc, InputError):
        return PluginError(ErrorCode.INVALID_INPUT, str(exc))
    if isinstance(exc, ConvertAborted):
        # Each file commits on its own (survey), so earlier files stay converted.
        return PluginError(
            ErrorCode.WRITE_FAILED,
            f"conversion stopped at {exc.failed_path}: {exc}. {exc.converted} file(s) were "
            f"already converted and saved; {exc.not_attempted} not attempted",
        )
    if isinstance(exc, DependencyMissingError):
        return PluginError(ErrorCode.FFMPEG_MISSING, str(exc))
    return None


@contextmanager
def rbe_lock(db_dir: Path, timeout: float = RBE_LOCK_TIMEOUT_S) -> Iterator[None]:
    """rekordbox-edit's single-writer lock (D-18). Re-entrant within this process,
    so RBE's own writing() can take it again inside."""
    try:
        with database_lock(db_dir, "claude-rekordbox", timeout):
            yield
    except DatabaseBusyError as exc:
        raise PluginError(ErrorCode.LOCKED, str(exc)) from exc


def execute(
    db_path: Path,
    *,
    unlock: bool,
    engine: Engine,
    run: Callable[[Rekordbox6Database], Outcome],
) -> Outcome:
    """Run one plan on a fresh write handle.

    The caller holds both locks. PRB plans commit once for the whole plan and
    roll back on any error (D-16). RBE plans commit inside the RBE call (D-09).
    """
    with write_handle(db_path, unlock=unlock) as db:
        if engine == "rbe":
            return run(db)
        try:
            outcome = run(db)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        return outcome
