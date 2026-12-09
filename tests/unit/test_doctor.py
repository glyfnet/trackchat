"""`trackchat doctor`, the setup check, and the setup hook (NFR-09)."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from trackchat import __main__ as entry
from trackchat import doctor
from trackchat.library import processes
from trackchat.runtime import Runtime

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def no_processes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(processes, "rekordbox_running", lambda: False)
    monkeypatch.setattr(processes, "agent_running", lambda: False)
    # Never read the real desktop app's config from a test.
    monkeypatch.setenv("TRACKCHAT_DESKTOP_CONFIG", str(tmp_path / "no-app" / "config.json"))


@pytest.fixture
def rt(tmp_path: Path) -> Iterator[Runtime]:
    runtime = Runtime(tmp_path, db_path=tmp_path / "missing" / "master.db")
    yield runtime
    runtime.close()


def levels(checks: list[doctor.Check]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for c in checks:
        out.setdefault(c.name, []).append(c.level)
    return out


def test_no_library_fails(rt: Runtime) -> None:
    checks = doctor.run_checks(rt, which=lambda _: "/bin/x")
    got = levels(checks)
    assert got["python"] == ["OK"]
    assert got["library"] == ["FAIL", "INFO"]
    assert got["config"] == ["INFO"] and got["ffmpeg"] == ["OK"]
    out = io.StringIO()
    assert doctor.report(checks, out) == 1
    assert "not complete" in out.getvalue()
    assert "missing" in out.getvalue()  # says where it looked


def test_missing_ffmpeg_is_only_a_warning() -> None:
    check = doctor._ffmpeg_check(lambda tool: None if tool == "ffprobe" else "/bin/ffmpeg")
    assert check.level == "WARN" and "ffprobe" in check.detail and "ffmpeg " not in check.detail
    out = io.StringIO()
    assert doctor.report([check], out) == 0
    assert "Ready" in out.getvalue()


def test_config_problem_is_a_warning(rt: Runtime) -> None:
    (rt.data_dir / "config.toml").write_text("nope = 1\n")
    got = levels(doctor.run_checks(rt, which=lambda _: None))
    assert got["config"] == ["WARN"]


def test_unexpected_error_is_reported(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_: Runtime) -> None:
        raise RuntimeError("bad key")

    monkeypatch.setattr(doctor, "library_status", boom)
    checks = doctor.run_checks(rt, which=lambda _: None)
    assert any(c.level == "FAIL" and "bad key" in c.detail for c in checks)


def test_entry_point_runs_doctor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "config.toml").write_text(f'db_path = "{(tmp_path / "x.db").as_posix()}"\n')
    monkeypatch.setenv("TRACKCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["trackchat", "doctor"])
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 1
    assert "[FAIL] library" in capsys.readouterr().out


def test_entry_point_rejects_unknown_args(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["trackchat", "nope"])
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "usage" in captured.err


def test_setup_skill_uses_the_manifest_command() -> None:
    """The skill installs exactly what the server will run, without dev tools."""
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    server = manifest["mcpServers"]["trackchat"]
    assert "--no-dev" in server["args"]
    skill = (ROOT / "skills" / "setup" / "SKILL.md").read_text(encoding="utf-8")
    command = re.search(r"^\s*UV_PROJECT_ENVIRONMENT=.*$", skill, re.MULTILINE)
    assert command
    args = command.group(0).replace('"', "").split()
    env = server["env"]["UV_PROJECT_ENVIRONMENT"]
    assert args[0] == f"UV_PROJECT_ENVIRONMENT={env}"
    assert args[1:] == [server["command"], *server["args"], "doctor"]


def test_hooks_json_runs_the_uv_check() -> None:
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())
    start = hooks["hooks"]["SessionStart"][0]["hooks"][0]
    assert "check_uv.sh" in start["command"] and start["shell"] == "bash"


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX sh")
@pytest.mark.parametrize("uv_present", [True, False])
def test_check_uv_hook(tmp_path: Path, uv_present: bool) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if uv_present:
        fake = bin_dir / "uv"
        fake.write_text("#!/bin/sh\nexit 0\n")
        fake.chmod(0o755)
    sh = shutil.which("sh")
    assert sh
    env = {**os.environ, "PATH": str(bin_dir)}
    result = subprocess.run(
        [sh, str(ROOT / "hooks" / "check_uv.sh")],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0
    if uv_present:
        assert result.stdout == ""
    else:
        payload = json.loads(result.stdout)
        assert "uv" in payload["systemMessage"]
        assert payload["hookSpecificOutput"]["hookEventName"] == "SessionStart"
