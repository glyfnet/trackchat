"""Skills are well-formed and only rely on tools the server has (spec §11)."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest
from mcp import Client

from claude_rekordbox.runtime import Runtime
from claude_rekordbox.server import build_server

SKILLS = Path(__file__).resolve().parents[2] / "skills"
SKILL_FILES = sorted(SKILLS.glob("*/SKILL.md"))


def frontmatter(text: str) -> dict[str, str]:
    match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    assert match, "missing frontmatter"
    out = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        out[key.strip()] = value.strip()
    return out


def server_tools(tmp_path: Path) -> set[str]:
    rt = Runtime(tmp_path, db_path=tmp_path / "none.db")

    async def go() -> set[str]:
        async with Client(build_server(rt)) as client:
            return {t.name for t in (await client.list_tools()).tools}

    try:
        return asyncio.run(go())
    finally:
        rt.close()


def test_there_are_skills() -> None:
    assert SKILL_FILES


@pytest.mark.parametrize("path", SKILL_FILES, ids=lambda p: p.parent.name)
def test_skill(path: Path, tmp_path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    meta = frontmatter(text)
    assert meta["name"] == path.parent.name
    assert len(meta["description"]) > 40
    assert re.search(r"FR-\d\d", text), "a skill names the FRs it implements"
    tools_line = re.search(r"^Tools: (.*?)(?:\n\n)", text, re.MULTILINE | re.DOTALL)
    assert tools_line, "a skill lists the tools it uses"
    required = {
        name
        for name, optional in re.findall(r"`(\w+)`(\s+\(if available\))?", tools_line.group(1))
        if not optional
    }
    missing = required - server_tools(tmp_path)
    assert not missing, f"skill uses tools the server lacks: {missing}"
