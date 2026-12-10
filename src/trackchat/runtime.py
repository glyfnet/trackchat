"""Per-process state shared by the tools: data folder, config, library handle.

Every library call runs on one dedicated worker thread (spec §6.1,
"Threading"), so tool handlers can be async without sharing a SQLAlchemy
session across threads.
"""

from __future__ import annotations

import asyncio
import contextvars
import functools
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import ParamSpec, TypeVar

from trackchat.config import ConfigState, default_data_dir, load_config
from trackchat.library.session import Library
from trackchat.safety.plans import PlanStore

P = ParamSpec("P")
R = TypeVar("R")


class Runtime:
    def __init__(
        self,
        data_dir: Path | None = None,
        *,
        db_path: Path | None = None,
        unlock: bool = True,
    ) -> None:
        """`db_path` and `unlock` are test overrides; normally config.toml decides."""
        self.data_dir = data_dir if data_dir is not None else default_data_dir()
        self._db_path_override = db_path
        self._unlock = unlock
        self._library: Library | None = None
        self.plans = PlanStore()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rekordbox-lib")

    def load_config(self) -> ConfigState:
        return load_config(self.data_dir)

    def library(self, state: ConfigState) -> Library:
        """The Library for the configured path, replaced if `db_path` changed."""
        if self._db_path_override is not None:
            want: Path | None = self._db_path_override
        elif state.config.db_path:
            want = Path(state.config.db_path)
        else:
            want = None
        if self._library is None or self._library.override != want:
            if self._library is not None:
                self._library.close()
            self._library = Library(want, unlock=self._unlock)
        return self._library

    async def run(self, fn: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
        """Run a synchronous library function on the library thread.

        The caller's context goes with it, so `progress.step` reaches the
        recorder of the tool call that asked (D-33).
        """
        loop = asyncio.get_running_loop()
        call = functools.partial(fn, *args, **kwargs)
        ctx = contextvars.copy_context()
        return await loop.run_in_executor(self._executor, functools.partial(ctx.run, call))

    def close(self) -> None:
        if self._library is not None:
            self._executor.submit(self._library.close).result()
        self._executor.shutdown(wait=True)
