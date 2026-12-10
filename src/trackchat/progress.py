"""What a slow tool is doing, step by step (spec §8 "Progress", FR-98, D-33).

A tool's library code calls `step("Backing up the library (1.2 GB)")` as it
goes. Each step is:

- kept, and returned in the result's `steps` list, so Claude can tell the
  user what happened even when the client shows no live progress;
- sent at once as an MCP progress notification when the client asked for
  progress (a `progressToken`), as a best effort: a failed send is ignored;
- logged to stderr (D-12).

The recorder lives in a ContextVar. `tool_boundary` starts one per call and
`Runtime.run` copies the context into the library thread, so library code
needs no extra argument.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
from collections.abc import Awaitable, Callable
from contextvars import ContextVar, Token

log = logging.getLogger("trackchat")

#: Sends one progress notification: (count so far, message).
Sender = Callable[[int, str], Awaitable[None]]


class Progress:
    def __init__(
        self, send: Sender | None = None, loop: asyncio.AbstractEventLoop | None = None
    ) -> None:
        self.steps: list[str] = []
        self._send = send
        self._loop = loop
        self._pending: list[asyncio.Future[None] | concurrent.futures.Future[None]] = []

    def step(self, message: str) -> None:
        self.steps.append(message)
        log.info("step: %s", message)
        if self._send is None or self._loop is None:
            return
        coro = _quiet(self._send(len(self.steps), message))
        try:
            if _on_loop(self._loop):
                self._pending.append(self._loop.create_task(coro))
            else:
                self._pending.append(asyncio.run_coroutine_threadsafe(coro, self._loop))
        except RuntimeError:  # the loop is closed: progress is best effort
            coro.close()

    async def flush(self, timeout: float = 2.0) -> None:
        """Wait briefly for the notifications already queued, so they reach the
        client before the result does."""
        waits = [
            asyncio.wrap_future(f) if not isinstance(f, asyncio.Future) else f
            for f in self._pending
        ]
        self._pending = []
        if waits:
            await asyncio.wait(waits, timeout=timeout)


async def _quiet(send: Awaitable[None]) -> None:
    try:
        await send
    except Exception:
        log.debug("progress notification not sent", exc_info=True)


def _on_loop(loop: asyncio.AbstractEventLoop) -> bool:
    try:
        return asyncio.get_running_loop() is loop
    except RuntimeError:
        return False


_current: ContextVar[Progress | None] = ContextVar("trackchat_progress", default=None)


def start(progress: Progress) -> Token[Progress | None]:
    """Make `progress` the current recorder; returns a token for `stop`."""
    return _current.set(progress)


def stop(token: Token[Progress | None]) -> None:
    _current.reset(token)


def step(message: str) -> None:
    """Record one step of the current tool call; does nothing outside one."""
    progress = _current.get()
    if progress is not None:
        progress.step(message)


def human_size(size: int) -> str:
    """1536 -> "1.5 KB", for step messages."""
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    raise AssertionError("unreachable")
