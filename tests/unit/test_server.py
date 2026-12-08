"""MCP-level tests with the SDK's in-process client (spec §12.2, "MCP" layer)."""

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library import processes
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.server import build_server, tool_boundary


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture
def rt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Runtime]:
    """A runtime with no library, so these tests run anywhere (CI included)."""
    monkeypatch.setattr(processes, "rekordbox_running", lambda: False)
    monkeypatch.setattr(processes, "agent_running", lambda: False)
    runtime = Runtime(tmp_path, db_path=tmp_path / "none" / "master.db")
    yield runtime
    runtime.close()


def test_lists_status_tool_as_read_only(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            return await client.list_tools()

    tools = {t.name: t for t in run(go()).tools}
    assert "get_library_status" in tools
    ann = tools["get_library_status"].annotations
    assert ann is not None and ann.read_only_hint is True
    assert tools["get_library_status"].output_schema is not None


def test_status_without_library_is_not_an_error(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            return await client.call_tool("get_library_status", {})

    result = run(go())
    assert not result.is_error
    assert result.structured_content is not None
    assert result.structured_content["mode"] == "no_library"
    assert result.structured_content["writes_enabled"] is False


def test_boundary_prefixes_plugin_error_code() -> None:
    @tool_boundary
    async def fails() -> None:
        raise PluginError(ErrorCode.WRITES_DISABLED, "writes are off")

    with pytest.raises(Exception) as info:
        run(fails())
    assert str(info.value) == "WRITES_DISABLED: writes are off"


def test_boundary_wraps_unexpected_errors_as_internal() -> None:
    @tool_boundary
    async def crashes() -> None:
        raise KeyError("boom")

    with pytest.raises(Exception) as info:
        run(crashes())
    assert str(info.value).startswith("INTERNAL: KeyError")


def test_long_messages_are_truncated() -> None:
    err = PluginError(ErrorCode.INVALID_INPUT, "x" * 5000)
    assert len(err.as_text()) == 2000
