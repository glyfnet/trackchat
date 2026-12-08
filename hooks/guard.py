"""PreToolUse guard (spec D-21, FR-57). Standard library only.

Stops Claude's own file tools from changing:
- the plugin's data folder (config.toml with writes_enabled, backups, change log),
- Rekordbox's database files (master.db*, masterPlaylists6.xml) in the library folder.

Reads the hook event as JSON on stdin. Exit code 2 blocks the tool call and
shows stderr to Claude. Bash matching is best-effort: it looks for the
protected paths in the command text.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

DB_FILES = re.compile(r"(^|[\\/])(master\.db(-wal|-shm)?|masterPlaylists6\.xml)$", re.IGNORECASE)
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def data_dir() -> Path:
    override = os.environ.get("CLAUDE_REKORDBOX_DATA_DIR")
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "claude-rekordbox"
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local")
        return Path(base) / "claude-rekordbox"
    base = os.environ.get("XDG_DATA_HOME") or str(home / ".local" / "share")
    return Path(base) / "claude-rekordbox"


def library_dirs(data: Path) -> list[Path]:
    home = Path.home()
    dirs = [home / "Library" / "Pioneer" / "rekordbox"]
    appdata = os.environ.get("APPDATA")
    if appdata:
        dirs.append(Path(appdata) / "Pioneer" / "rekordbox")
    try:
        text = (data / "config.toml").read_text(encoding="utf-8")
        m = re.search(r"""^\s*db_path\s*=\s*["']([^"']+)["']""", text, re.MULTILINE)
        if m:
            dirs.append(Path(m.group(1)).expanduser().parent)
    except OSError:
        pass
    return dirs


def norm(p: str | Path) -> str:
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(p))))


def inside(path: str, folder: Path) -> bool:
    p, f = norm(path), norm(folder)
    return p == f or p.startswith(f.rstrip("\\/") + os.sep)


def check_path(path: str, data: Path, libs: list[Path]) -> str | None:
    if inside(path, data):
        return f"{path} is in the rekordbox plugin's data folder (config, backups, change log)"
    if DB_FILES.search(path) and any(inside(path, d) for d in libs):
        return f"{path} is a Rekordbox database file"
    return None


def check_command(command: str, data: Path, libs: list[Path]) -> str | None:
    folded = command.replace("\\\\", "\\")
    variants = {str(data), str(data).replace(str(Path.home()), "~")}
    for v in variants:
        if v in folded:
            return "the command touches the rekordbox plugin's data folder"
    if "writes_enabled" in command:
        return "only the user may change writes_enabled"
    for d in libs:
        for v in {str(d), str(d).replace(str(Path.home()), "~")}:
            if v in folded and re.search(r"master\.db|masterPlaylists6\.xml", command, re.I):
                return "the command touches Rekordbox's database files"
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
        data = data_dir()
        libs = library_dirs(data)
    except (ValueError, RuntimeError, OSError):
        return 0  # never break Claude's tools because the guard cannot run
    tool = event.get("tool_name", "")
    args = event.get("tool_input") or {}
    reason: str | None = None
    if tool in WRITE_TOOLS:
        path = args.get("file_path") or args.get("notebook_path") or ""
        reason = check_path(path, data, libs) if path else None
    elif tool == "Bash":
        reason = check_command(str(args.get("command", "")), data, libs)
    if reason:
        print(
            f"Blocked by the rekordbox plugin: {reason}. Library changes go through the "
            "plugin's plan_* and apply_plan tools; the user edits config.toml themselves.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
