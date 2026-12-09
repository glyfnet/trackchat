"""`trackchat desktop install|uninstall`: connect the Claude desktop app (FR-85, D-26).

The desktop app starts the local MCP servers listed under `mcpServers` in
its `claude_desktop_config.json`, on the user's computer, and offers their
tools in chat. This module adds or removes the `trackchat` entry there. The
entry runs `<this Python> -m trackchat`, so it points at whatever install
the user ran the command from (`uv tool install`, a checkout, the plugin's
venv), with an absolute path: apps opened from the Dock don't get the
shell's PATH.

Every other key in the file is kept as it was. Before each change the old
file is copied to `<data_dir>/desktop-config-backups/`, and the new file is
written atomically. Nothing here touches the Rekordbox library.

Like `doctor`, this command prints to stdout: it is not the MCP transport.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, TextIO

from trackchat.config import default_data_dir

SERVER_NAME = "trackchat"
CONFIG_NAME = "claude_desktop_config.json"
#: Overrides where the desktop app's config file is looked for (tests, unusual installs).
CONFIG_ENV = "TRACKCHAT_DESKTOP_CONFIG"
BACKUP_DIR = "desktop-config-backups"
BACKUP_KEEP = 10

Action = Literal["added", "replaced", "unchanged", "removed", "absent"]


class DesktopError(Exception):
    """A problem the user can fix; the message says how."""


@dataclass(frozen=True)
class Result:
    action: Action
    config_path: Path
    backup: Path | None = None


def default_config_path(
    platform: str = sys.platform,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Where the desktop app keeps its config on this platform."""
    env = os.environ if env is None else env
    override = env.get(CONFIG_ENV)
    if override:
        return Path(override).expanduser()
    home = Path.home() if home is None else home
    if platform == "darwin":
        return home / "Library" / "Application Support" / "Claude" / CONFIG_NAME
    if platform == "win32":
        appdata = env.get("APPDATA")
        base = Path(appdata) if appdata else home / "AppData" / "Roaming"
        return base / "Claude" / CONFIG_NAME
    xdg = env.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else home / ".config") / "Claude" / CONFIG_NAME


def server_entry(executable: str, path_env: str | None) -> dict[str, Any]:
    """The `mcpServers.trackchat` value: this Python, run as `-m trackchat`.

    PATH is copied from the shell that ran the install, so the server finds
    FFmpeg (FR-45) when the desktop app is opened from the Dock.
    """
    entry: dict[str, Any] = {"command": executable, "args": ["-m", "trackchat"]}
    if path_env:
        entry["env"] = {"PATH": path_env}
    return entry


def environment_problem(prefix: str) -> tuple[Literal["refuse", "warn"], str] | None:
    """Whether this Python is a poor target for the desktop app to start.

    `uvx` and `uv run --with` environments live in uv's cache and can be
    deleted at any time. The plugin's venv goes when the plugin is removed.
    """
    parts = Path(prefix).parts
    if any(p.startswith(("archive-v", "builds-v")) for p in parts):
        return (
            "refuse",
            "this is a temporary uv environment that uv may delete. Install trackchat "
            "first (uv tool install git+https://github.com/glyfnet/trackchat), "
            "then run: trackchat desktop install",
        )
    norm = Path(prefix).as_posix()
    if "/.claude/plugins/data/" in norm:
        return (
            "warn",
            "this is the Claude Code plugin's environment: the desktop app loses trackchat "
            "if the plugin is uninstalled.",
        )
    return None


def _read(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DesktopError(
            f"cannot read {path}: {exc}. Fix or remove the file in the desktop app "
            "(Settings > Developer > Edit Config), then try again."
        ) from exc
    if not isinstance(data, dict):
        raise DesktopError(f"{path} does not hold a JSON object; it was left unchanged.")
    servers = data.get("mcpServers", {})
    if not isinstance(servers, dict):
        raise DesktopError(f"mcpServers in {path} is not a JSON object; it was left unchanged.")
    return data


def _backup(path: Path, backup_dir: Path, now: datetime) -> Path | None:
    if not path.exists():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"claude_desktop_config.{now.strftime('%Y%m%dT%H%M%S%fZ')}.json"
    shutil.copy2(path, target)  # keeps the file's permissions (0600 on macOS)
    for old in sorted(backup_dir.glob("claude_desktop_config.*.json"))[:-BACKUP_KEEP]:
        old.unlink(missing_ok=True)
    return target


def _write(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_name(path.name + ".trackchat-tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if path.exists():
        shutil.copymode(path, tmp)
    os.replace(tmp, path)


def install(
    config_path: Path, entry: dict[str, Any], backup_dir: Path, now: datetime | None = None
) -> Result:
    if not config_path.parent.is_dir():
        raise DesktopError(
            f"the Claude desktop app's folder was not found ({config_path.parent}). "
            "Install the desktop app and open it once, then try again."
        )
    data = _read(config_path)
    servers: dict[str, Any] = data.get("mcpServers", {})
    current = servers.get(SERVER_NAME)
    if current == entry:
        return Result("unchanged", config_path)
    backup = _backup(config_path, backup_dir, now or datetime.now(UTC))
    servers[SERVER_NAME] = entry
    data["mcpServers"] = servers
    _write(config_path, data)
    return Result("added" if current is None else "replaced", config_path, backup)


def uninstall(config_path: Path, backup_dir: Path, now: datetime | None = None) -> Result:
    data = _read(config_path)
    servers: dict[str, Any] = data.get("mcpServers", {})
    if SERVER_NAME not in servers:
        return Result("absent", config_path)
    backup = _backup(config_path, backup_dir, now or datetime.now(UTC))
    del servers[SERVER_NAME]
    if servers:
        data["mcpServers"] = servers
    else:
        data.pop("mcpServers", None)
    _write(config_path, data)
    return Result("removed", config_path, backup)


def connection_state(config_path: Path) -> tuple[Literal["missing", "off", "on", "broken"], str]:
    """For `trackchat doctor`: is the desktop app set up to start trackchat?"""
    if not config_path.parent.is_dir():
        return "missing", "Claude desktop app not found."
    try:
        servers = _read(config_path).get("mcpServers", {})
    except DesktopError as exc:
        return "broken", str(exc)
    entry = servers.get(SERVER_NAME)
    if entry is None:
        return "off", "Not connected to the Claude desktop app. Run: trackchat desktop install"
    command = entry.get("command") if isinstance(entry, dict) else None
    if not isinstance(command, str) or not Path(command).exists():
        return "broken", (
            f"The desktop app's trackchat entry points at {command!r}, which no longer "
            "exists. Run: trackchat desktop install"
        )
    return "on", f"Connected to the Claude desktop app ({config_path})."


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trackchat desktop",
        description="Connect trackchat to the Claude desktop app.",
    )
    sub = parser.add_subparsers(dest="action", required=True)
    for name, help_text in (
        ("install", "add trackchat to the desktop app's local MCP servers"),
        ("uninstall", "remove trackchat from the desktop app's local MCP servers"),
    ):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--config", type=Path, help="path to claude_desktop_config.json")
        if name == "install":
            cmd.add_argument(
                "--dry-run", action="store_true", help="print the entry without writing it"
            )
    return parser


def main(argv: list[str], out: TextIO | None = None) -> int:
    out = out or sys.stdout
    args = _parser().parse_args(argv)
    config_path: Path = args.config or default_config_path()
    backup_dir = default_data_dir() / BACKUP_DIR
    try:
        if args.action == "uninstall":
            result = uninstall(config_path, backup_dir)
            if result.action == "absent":
                out.write(f"trackchat was not in {config_path}; nothing to do.\n")
                return 0
            out.write(f"Removed trackchat from {config_path}.\n")
        else:
            problem = environment_problem(sys.prefix)
            if problem and problem[0] == "refuse":
                raise DesktopError(problem[1])
            entry = server_entry(sys.executable, os.environ.get("PATH"))
            if args.dry_run:
                out.write(json.dumps({"mcpServers": {SERVER_NAME: entry}}, indent=2) + "\n")
                return 0
            if problem:
                out.write(f"Warning: {problem[1]}\n")
            result = install(config_path, entry, backup_dir)
            if result.action == "unchanged":
                out.write(f"trackchat is already set up in {config_path}.\n")
                return 0
            out.write(f"{result.action.capitalize()} trackchat in {config_path}.\n")
    except DesktopError as exc:
        sys.stderr.write(f"trackchat desktop: {exc}\n")
        return 1
    if result.backup:
        out.write(f"The previous file is saved at {result.backup}.\n")
    out.write("Quit the Claude desktop app completely and open it again to apply this.\n")
    return 0
