"""`trackchat desktop install|uninstall` and its doctor check (FR-85, D-26)."""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from trackchat import __main__ as entry
from trackchat import desktop, doctor

ENTRY = desktop.server_entry("/opt/py/bin/python", "/usr/bin:/opt/homebrew/bin")


@pytest.fixture
def app_dir(tmp_path: Path) -> Path:
    d = tmp_path / "Claude"
    d.mkdir()
    return d


@pytest.fixture
def cfg(app_dir: Path) -> Path:
    return app_dir / desktop.CONFIG_NAME


def write(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def test_config_path_per_platform(tmp_path: Path) -> None:
    home = tmp_path
    mac = desktop.default_config_path("darwin", {}, home)
    assert mac == home / "Library" / "Application Support" / "Claude" / desktop.CONFIG_NAME
    win = desktop.default_config_path("win32", {"APPDATA": str(tmp_path / "Roaming")}, home)
    assert win == tmp_path / "Roaming" / "Claude" / desktop.CONFIG_NAME
    assert desktop.default_config_path("linux", {}, home) == (
        home / ".config" / "Claude" / desktop.CONFIG_NAME
    )
    override = desktop.default_config_path("darwin", {desktop.CONFIG_ENV: "/x/c.json"}, home)
    assert override == Path("/x/c.json")


def test_entry_runs_this_python_with_path() -> None:
    assert ENTRY == {
        "command": "/opt/py/bin/python",
        "args": ["-m", "trackchat"],
        "env": {"PATH": "/usr/bin:/opt/homebrew/bin"},
    }
    assert "env" not in desktop.server_entry("/py", None)


def test_python_dash_m_runs_the_entry_point() -> None:
    """The entry's `-m trackchat` reaches `main()` (exit 2 = usage, not ImportError)."""
    done = subprocess.run(
        [sys.executable, "-m", "trackchat", "nope"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 2 and "usage" in done.stderr


def test_install_creates_the_file(cfg: Path, tmp_path: Path) -> None:
    result = desktop.install(cfg, ENTRY, tmp_path / "bk")
    assert result.action == "added" and result.backup is None
    assert read(cfg) == {"mcpServers": {"trackchat": ENTRY}}


def test_install_keeps_everything_else(cfg: Path, tmp_path: Path) -> None:
    original = {"preferences": {"a": 1}, "mcpServers": {"other": {"command": "x"}}}
    write(cfg, original)
    os.chmod(cfg, 0o600)
    result = desktop.install(cfg, ENTRY, tmp_path / "bk")
    assert result.action == "added"
    assert read(cfg) == {
        "preferences": {"a": 1},
        "mcpServers": {"other": {"command": "x"}, "trackchat": ENTRY},
    }
    assert result.backup is not None and read(result.backup) == original
    if os.name == "posix":
        assert stat.S_IMODE(cfg.stat().st_mode) == 0o600
        assert stat.S_IMODE(result.backup.stat().st_mode) == 0o600
    assert not list(cfg.parent.glob("*.trackchat-tmp"))


def test_install_again_is_a_no_op(cfg: Path, tmp_path: Path) -> None:
    desktop.install(cfg, ENTRY, tmp_path / "bk")
    before = cfg.read_bytes()
    result = desktop.install(cfg, ENTRY, tmp_path / "bk")
    assert result.action == "unchanged" and result.backup is None
    assert cfg.read_bytes() == before


def test_install_replaces_an_old_entry(cfg: Path, tmp_path: Path) -> None:
    write(cfg, {"mcpServers": {"trackchat": {"command": "/old/python"}}})
    result = desktop.install(cfg, ENTRY, tmp_path / "bk")
    assert result.action == "replaced" and read(cfg)["mcpServers"]["trackchat"] == ENTRY


def test_install_needs_the_desktop_app(tmp_path: Path) -> None:
    with pytest.raises(desktop.DesktopError, match="open it once"):
        desktop.install(tmp_path / "nope" / desktop.CONFIG_NAME, ENTRY, tmp_path / "bk")


@pytest.mark.parametrize("text", ["{not json", "[1, 2]", '{"mcpServers": []}'])
def test_bad_file_is_left_alone(cfg: Path, tmp_path: Path, text: str) -> None:
    cfg.write_text(text, encoding="utf-8")
    with pytest.raises(desktop.DesktopError):
        desktop.install(cfg, ENTRY, tmp_path / "bk")
    assert cfg.read_text(encoding="utf-8") == text
    assert not (tmp_path / "bk").exists()


def test_backups_are_pruned(cfg: Path, tmp_path: Path) -> None:
    start = datetime(2026, 12, 9, tzinfo=UTC)
    for i in range(desktop.BACKUP_KEEP + 3):
        write(cfg, {"n": i})
        desktop.install(cfg, ENTRY, tmp_path / "bk", now=start + timedelta(seconds=i))
    backups = sorted((tmp_path / "bk").glob("*.json"))
    assert len(backups) == desktop.BACKUP_KEEP
    assert read(backups[-1]) == {"n": desktop.BACKUP_KEEP + 2}


def test_uninstall(cfg: Path, tmp_path: Path) -> None:
    write(cfg, {"preferences": {}, "mcpServers": {"trackchat": ENTRY, "other": {}}})
    assert desktop.uninstall(cfg, tmp_path / "bk").action == "removed"
    assert read(cfg) == {"preferences": {}, "mcpServers": {"other": {}}}
    write(cfg, {"preferences": {}, "mcpServers": {"trackchat": ENTRY}})
    desktop.uninstall(cfg, tmp_path / "bk")
    assert read(cfg) == {"preferences": {}}
    assert desktop.uninstall(cfg, tmp_path / "bk").action == "absent"


def test_environment_problem() -> None:
    uvx = desktop.environment_problem("/Users/x/.cache/uv/archive-v0/abc123")
    assert uvx is not None and uvx[0] == "refuse"
    plugin = desktop.environment_problem("/Users/x/.claude/plugins/data/trackchat-tc/venv")
    assert plugin is not None and plugin[0] == "warn"
    assert desktop.environment_problem("/Users/x/.local/share/uv/tools/trackchat") is None


def test_connection_state(cfg: Path, tmp_path: Path) -> None:
    assert desktop.connection_state(tmp_path / "no" / "c.json")[0] == "missing"
    assert desktop.connection_state(cfg)[0] == "off"
    write(cfg, {"mcpServers": {"trackchat": {"command": str(tmp_path / "gone")}}})
    assert desktop.connection_state(cfg)[0] == "broken"
    write(cfg, {"mcpServers": {"trackchat": {"command": sys.executable}}})
    assert desktop.connection_state(cfg)[0] == "on"
    cfg.write_text("{", encoding="utf-8")
    assert desktop.connection_state(cfg)[0] == "broken"


def test_doctor_reports_the_desktop_app(cfg: Path, tmp_path: Path) -> None:
    assert doctor._desktop_check(tmp_path / "no" / "c.json") is None
    off = doctor._desktop_check(cfg)
    assert off is not None and off.level == "INFO" and "desktop install" in off.detail
    write(cfg, {"mcpServers": {"trackchat": {"command": sys.executable}}})
    on = doctor._desktop_check(cfg)
    assert on is not None and on.level == "OK"


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    d = tmp_path / "data"
    monkeypatch.setenv("TRACKCHAT_DATA_DIR", str(d))
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "venv"))
    return d


def test_cli_install_and_uninstall(cfg: Path, data_dir: Path) -> None:
    write(cfg, {"preferences": {"keep": True}})
    out = io.StringIO()
    assert desktop.main(["install", "--config", str(cfg)], out) == 0
    assert "Added trackchat" in out.getvalue() and "open it again" in out.getvalue()
    assert read(cfg)["mcpServers"]["trackchat"]["command"] == sys.executable
    assert list((data_dir / desktop.BACKUP_DIR).glob("*.json"))
    out = io.StringIO()
    assert desktop.main(["install", "--config", str(cfg)], out) == 0
    assert "already set up" in out.getvalue()
    out = io.StringIO()
    assert desktop.main(["uninstall", "--config", str(cfg)], out) == 0
    assert read(cfg) == {"preferences": {"keep": True}}
    out = io.StringIO()
    assert desktop.main(["uninstall", "--config", str(cfg)], out) == 0
    assert "nothing to do" in out.getvalue()


def test_cli_dry_run_writes_nothing(cfg: Path, data_dir: Path) -> None:
    out = io.StringIO()
    assert desktop.main(["install", "--dry-run", "--config", str(cfg)], out) == 0
    assert json.loads(out.getvalue())["mcpServers"]["trackchat"]["args"] == ["-m", "trackchat"]
    assert not cfg.exists()


def test_cli_refuses_a_temporary_environment(
    cfg: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "prefix", "/Users/x/.cache/uv/archive-v0/abc")
    assert desktop.main(["install", "--config", str(cfg)], io.StringIO()) == 1
    assert "uv tool install" in capsys.readouterr().err
    assert not cfg.exists()


def test_cli_warns_for_the_plugin_environment(
    cfg: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "prefix", "/Users/x/.claude/plugins/data/tc/venv")
    out = io.StringIO()
    assert desktop.main(["install", "--config", str(cfg)], out) == 0
    assert out.getvalue().startswith("Warning:")


def test_cli_reports_errors(
    tmp_path: Path, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "nope" / desktop.CONFIG_NAME
    assert desktop.main(["install", "--config", str(missing)], io.StringIO()) == 1
    assert "open it once" in capsys.readouterr().err


def test_entry_point_routes_desktop(
    cfg: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(desktop.CONFIG_ENV, str(cfg))
    monkeypatch.setattr(sys, "argv", ["trackchat", "desktop", "install"])
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 0 and "trackchat" in read(cfg)["mcpServers"]
