"""enable_writes, disable_writes, `trackchat writes on|off` and the dialog (D-28, FR-03)."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from trackchat import __main__ as entry
from trackchat.config import load_config, set_writes_enabled
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import processes
from trackchat.runtime import Runtime
from trackchat.server import build_server
from trackchat.tools import writes


@pytest.fixture
def rt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Runtime]:
    monkeypatch.setattr(processes, "rekordbox_running", lambda: False)
    monkeypatch.setattr(processes, "agent_running", lambda: False)
    runtime = Runtime(tmp_path, db_path=tmp_path / "none" / "master.db")
    yield runtime
    runtime.close()


def cfg(rt: Runtime) -> Path:
    return rt.data_dir / "config.toml"


# --- config.toml --------------------------------------------------------------


def test_set_creates_the_file(tmp_path: Path) -> None:
    assert set_writes_enabled(tmp_path, True).writes_enabled
    assert (tmp_path / "config.toml").read_text() == "writes_enabled = true\n"


def test_set_keeps_other_lines(tmp_path: Path) -> None:
    text = '# mine\npage_size = 20\nwrites_enabled = false  # note\ndb_path = "x"\n'
    (tmp_path / "config.toml").write_text(text)
    set_writes_enabled(tmp_path, True)
    got = (tmp_path / "config.toml").read_text()
    assert got == '# mine\npage_size = 20\nwrites_enabled = true\ndb_path = "x"\n'
    assert load_config(tmp_path).config.page_size == 20


def test_set_appends_when_missing(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text("page_size = 20")
    set_writes_enabled(tmp_path, True)
    assert (tmp_path / "config.toml").read_text() == "page_size = 20\nwrites_enabled = true\n"
    set_writes_enabled(tmp_path, False)
    assert not load_config(tmp_path).config.writes_enabled


def test_set_leaves_an_invalid_file_alone(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text("nope = 1\n")
    with pytest.raises(ValueError, match="Fix the file"):
        set_writes_enabled(tmp_path, True)
    assert (tmp_path / "config.toml").read_text() == "nope = 1\n"


def test_set_undoes_a_change_that_breaks_the_file(tmp_path: Path) -> None:
    # A table header after which writes_enabled would land in the wrong table.
    text = "page_size = 20\n[extra]\n"
    (tmp_path / "config.toml").write_text(text)
    with pytest.raises(ValueError):
        set_writes_enabled(tmp_path, True)
    assert (tmp_path / "config.toml").read_text() == text


# --- the dialog -------------------------------------------------------------


class FakeRun:
    def __init__(self, stdout: str = "", code: int = 0, exc: Exception | None = None) -> None:
        self.stdout, self.code, self.exc = stdout, code, exc
        self.argv: list[str] = []

    def __call__(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        self.argv = argv
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(argv, self.code, self.stdout, "")


@pytest.mark.parametrize(
    ("stdout", "code", "want"),
    [
        ("button returned:Turn on writes, gave up:false\n", 0, "yes"),
        ("", 1, "no"),  # Cancel: AppleScript error -128
        ("button returned:, gave up:true\n", 0, "timeout"),
        ("button returned:Something else, gave up:false\n", 0, "no"),
    ],
)
def test_mac_dialog(stdout: str, code: int, want: str) -> None:
    run = FakeRun(stdout, code)
    assert writes.ask_user("darwin", run) == want
    assert run.argv[0] == "osascript"
    script = run.argv[-1]
    assert 'default button "Cancel"' in script and f"giving up after {writes.TIMEOUT_S}" in script


@pytest.mark.parametrize(("stdout", "want"), [("6\r\n", "yes"), ("7\r\n", "no"), ("-1", "timeout")])
def test_windows_dialog(stdout: str, want: str) -> None:
    run = FakeRun(stdout)
    assert writes.ask_user("win32", run) == want
    assert run.argv[0] == "powershell" and "4 + 48 + 256 + 4096" in run.argv[-1]


def test_dialog_problems() -> None:
    assert writes.ask_user("linux", FakeRun()) == "unavailable"
    assert writes.ask_user("darwin", FakeRun(exc=FileNotFoundError())) == "unavailable"
    timeout = subprocess.TimeoutExpired("osascript", 1)
    assert writes.ask_user("darwin", FakeRun(exc=timeout)) == "timeout"


# --- the tools ----------------------------------------------------------------


def test_enable_after_yes(rt: Runtime) -> None:
    got = writes.enable_writes(rt, ask=lambda: "yes")
    assert got.outcome == "enabled" and got.writes_enabled
    assert rt.load_config().writes_enabled


@pytest.mark.parametrize(
    ("answer", "outcome"),
    [("no", "declined"), ("timeout", "timed_out"), ("unavailable", "unavailable")],
)
def test_enable_without_yes_changes_nothing(rt: Runtime, answer: Any, outcome: str) -> None:
    got = writes.enable_writes(rt, ask=lambda: answer)
    assert got.outcome == outcome and not got.writes_enabled
    assert not cfg(rt).exists()
    if answer != "no":
        assert "trackchat writes on" in got.message


def test_enable_when_already_on_asks_nobody(rt: Runtime) -> None:
    cfg(rt).write_text("writes_enabled = true\n")

    def never() -> Any:
        raise AssertionError("asked")

    assert writes.enable_writes(rt, ask=never).outcome == "unchanged"


def test_enable_with_an_invalid_file(rt: Runtime) -> None:
    cfg(rt).write_text("nope = 1\n")
    with pytest.raises(PluginError) as exc:
        writes.enable_writes(rt, ask=lambda: "yes")
    assert exc.value.code == ErrorCode.INVALID_INPUT


def test_disable(rt: Runtime) -> None:
    assert writes.disable_writes(rt).outcome == "unchanged"
    cfg(rt).write_text("writes_enabled = true\npage_size = 10\n")
    got = writes.disable_writes(rt)
    assert got.outcome == "disabled" and not rt.load_config().writes_enabled
    assert rt.load_config().config.page_size == 10
    cfg(rt).write_text("nope = 1\n")
    assert writes.disable_writes(rt).outcome == "unchanged"


def test_tools_over_mcp(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(writes, "ask_user", lambda: "no")

    async def go() -> Any:
        async with Client(build_server(rt)) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            asked = await client.call_tool("enable_writes", {})
            return tools, asked

    tools, asked = asyncio.run(go())
    for name in ("enable_writes", "disable_writes"):
        ann = tools[name].annotations
        assert ann is not None and ann.read_only_hint is False and ann.destructive_hint is False
        assert tools[name].input_schema.get("properties", {}) == {}  # Claude passes nothing
    assert asked.structured_content["outcome"] == "declined"
    assert not cfg(rt).exists()


# --- the command line ---------------------------------------------------------


def test_cli_writes_on_and_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TRACKCHAT_DATA_DIR", str(tmp_path))
    for word, want in (("on", True), ("off", False)):
        monkeypatch.setattr(sys, "argv", ["trackchat", "writes", word])
        with pytest.raises(SystemExit) as exc:
            entry.main()
        assert exc.value.code == 0 and load_config(tmp_path).config.writes_enabled is want
        assert f"Writes are {word}" in capsys.readouterr().out
    (tmp_path / "config.toml").write_text("nope = 1\n")
    monkeypatch.setattr(sys, "argv", ["trackchat", "writes", "on"])
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 1 and "Fix the file" in capsys.readouterr().err
