"""The plugin's own single-writer lock (spec §10.2 step 6, NFR-08)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock, Timeout

from claude_rekordbox.errors import ErrorCode, PluginError

LOCK_TIMEOUT_S = 5.0


@contextmanager
def plugin_lock(data_dir: Path, timeout: float = LOCK_TIMEOUT_S) -> Iterator[None]:
    data_dir.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(data_dir / "write.lock"))
    try:
        lock.acquire(timeout=timeout)
    except Timeout as exc:
        raise PluginError(
            ErrorCode.LOCKED, "another claude-rekordbox process is writing; try again shortly"
        ) from exc
    try:
        yield
    finally:
        lock.release()
