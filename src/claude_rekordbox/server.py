"""MCP wiring only: registers tools and maps errors (spec §3, D-20).

Stdout belongs to the MCP stdio transport (D-12); nothing here prints.
"""

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import ParamSpec, TypeVar

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel

from claude_rekordbox import __version__
from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.models.query import TrackQuery
from claude_rekordbox.models.status import LibraryStatus
from claude_rekordbox.models.track import TrackDetail, TrackPage
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.tools import search
from claude_rekordbox.tools.status import library_status

log = logging.getLogger("claude_rekordbox")

P = ParamSpec("P")
M = TypeVar("M", bound=BaseModel)

#: R and P tools (spec §8): they never write.
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)

INSTRUCTIONS = (
    "Tools for a local Rekordbox library. Every change is two steps: a plan_* tool returns "
    "a preview and a token, the user confirms, then apply_plan(token) writes it. "
    "Errors carry a stable code such as REKORDBOX_RUNNING or WRITES_DISABLED."
)


def compact_result(model: BaseModel) -> CallToolResult:
    """Structured output in full, plus a compact text copy (spec §8 output size).

    The SDK's default text copy is JSON indented by two spaces, which doubles
    the size of a page of tracks. The text omits null fields; the structured
    content keeps every field and is still validated against the output model.
    """
    text = model.model_dump_json(exclude_none=True)
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=model.model_dump(mode="json"),
    )


def tool_boundary(fn: Callable[P, Awaitable[M]]) -> Callable[P, Awaitable[CallToolResult]]:
    """Map every exception to a coded ToolError (D-20, NFR-13) and compact the result.

    Without this, the SDK shows the model only "Error executing tool <name>".
    `functools.wraps` keeps the original signature, so the SDK still derives
    the input and output schemas from `fn`.
    """

    @functools.wraps(fn)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> CallToolResult:
        try:
            return compact_result(await fn(*args, **kwargs))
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

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def search_tracks(query: TrackQuery) -> TrackPage:
        """Search the collection. All set filters must match (AND); values within one list
        field are alternatives (OR). Returns at most page_size tracks plus the total count;
        page with offset. query_echo shows how the query was understood: tell the user."""
        return await rt.run(search.search_tracks, rt, query)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def get_track(track_id: str) -> TrackDetail:
        """Full detail for one track: tags, file, cues, My Tags, playlists and play history."""
        return await rt.run(search.get_track, rt, track_id)

    return server
