"""Step-by-step progress: result `steps` and MCP progress notifications (FR-98, D-33)."""

from __future__ import annotations

import asyncio
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from mcp.server import MCPServer
from pydantic import BaseModel, Field

from trackchat import progress
from trackchat.runtime import Runtime
from trackchat.server import CONTEXT_ARG, build_server, tool_boundary


def run(coro: Any) -> Any:
    return asyncio.run(coro)


class Done(BaseModel):
    n: int
    steps: list[str] = Field(default_factory=list)


class Plain(BaseModel):
    n: int


def work(n: int) -> int:
    for i in range(n):
        progress.step(f"step {i + 1}")
    return n


@pytest.fixture
def rt(tmp_path: Path) -> Iterator[Runtime]:
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text(
        f"writes_enabled = true\nimport_folder = '{tmp_path / 'imports'}'\n"
    )
    runtime = Runtime(data, db_path=tmp_path / "none.db")
    yield runtime
    runtime.close()


def server(rt: Runtime) -> MCPServer:
    srv = MCPServer(name="t")

    @srv.tool()
    @tool_boundary
    async def slow(n: int) -> Done:
        return Done(n=await rt.run(work, n))

    @srv.tool()
    @tool_boundary
    async def plain(n: int) -> Plain:
        return Plain(n=await rt.run(work, n))

    return srv


def test_step_outside_a_tool_call_does_nothing() -> None:
    progress.step("nobody listening")  # no recorder: no error


def test_steps_reach_the_result_and_the_progress_callback(rt: Runtime) -> None:
    seen: list[tuple[float, str | None]] = []

    async def on_progress(value: float, total: float | None, message: str | None) -> None:
        seen.append((value, message))

    async def go() -> Any:
        async with Client(server(rt)) as client:
            return await client.call_tool("slow", {"n": 3}, progress_callback=on_progress)

    result = run(go())
    assert not result.is_error
    assert result.structured_content["steps"] == ["step 1", "step 2", "step 3"]
    assert sorted(seen) == [(1, "step 1"), (2, "step 2"), (3, "step 3")]


def test_steps_without_progress_token_still_in_result(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(server(rt)) as client:
            return await client.call_tool("slow", {"n": 2})

    assert run(go()).structured_content["steps"] == ["step 1", "step 2"]


def test_model_without_steps_field_is_unchanged(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(server(rt)) as client:
            return await client.call_tool("plain", {"n": 2})

    assert run(go()).structured_content == {"n": 2}


def test_context_argument_is_hidden_from_every_schema(rt: Runtime) -> None:
    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            return await client.list_tools()

    for tool in run(go()).tools:
        assert CONTEXT_ARG not in tool.input_schema.get("properties", {}), tool.name


def test_extract_zip_reports_its_steps(rt: Runtime, tmp_path: Path) -> None:
    z = tmp_path / "Album.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("01 One.mp3", b"a")
        zf.writestr("cover.jpg", b"c")

    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            return await client.call_tool("extract_zip", {"path": str(z)})

    steps = run(go()).structured_content["steps"]
    assert len(steps) == 2
    assert steps[0].startswith("Extracting 1 audio files")
    assert steps[1] == "Extracted 1 files; left 1 other files in the zip"


def test_human_size() -> None:
    assert progress.human_size(500) == "500 B"
    assert progress.human_size(1536) == "1.5 KB"
    assert progress.human_size(3 * 1024**3) == "3.0 GB"
