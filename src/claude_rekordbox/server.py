"""MCP wiring only: registers tools and maps errors (spec §3, D-20).

Stdout belongs to the MCP stdio transport (D-12); nothing here prints.
"""

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import ParamSpec, TypeVar

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from claude_rekordbox import __version__
from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.models.status import LibraryStatus
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.tools.status import library_status

log = logging.getLogger("claude_rekordbox")

P = ParamSpec("P")
R = TypeVar("R")

#: R and P tools (spec §8): they never write.
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)

INSTRUCTIONS = (
    "Tools for a local Rekordbox library. Every change is two steps: a plan_* tool returns "
    "a preview and a token, the user confirms, then apply_plan(token) writes it. "
    "Errors start with a stable code such as REKORDBOX_RUNNING or WRITES_DISABLED."
)


def tool_boundary(fn: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """Turn every exception into a ToolError whose text starts with a code (D-20, NFR-13).

    Without this, the SDK shows the model only "Error executing tool <name>".
    """

    @functools.wraps(fn)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await fn(*args, **kwargs)
        except PluginError as exc:
            log.info("tool %s failed: %s", fn.__name__, exc.code)
            raise ToolError(exc.as_text()) from exc
        except ToolError:
            raise
        except Exception as exc:
            log.exception("tool %s crashed", fn.__name__)
            internal = PluginError(ErrorCode.INTERNAL, f"{type(exc).__name__}: {exc}")
            raise ToolError(internal.as_text()) from exc

    return wrapper


def build_server(runtime: Runtime | None = None) -> MCPServer:
    rt = runtime if runtime is not None else Runtime()
    server = MCPServer(name="rekordbox", version=__version__, instructions=INSTRUCTIONS)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def get_library_status() -> LibraryStatus:
        """Report the library path, whether Rekordbox is running, whether writes are
        enabled (and how to enable them), and track and playlist counts. Call this first."""
        return await rt.run(library_status, rt)

    return server
