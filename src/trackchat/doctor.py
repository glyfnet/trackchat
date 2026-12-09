"""`trackchat doctor`: a setup check the user can run (NFR-09, FR-01).

It reads the config and opens the library read-only, exactly as the server
does, and prints a plain report. It never writes. Exit code 1 means the
plugin can't work yet (no library, or it can't be opened); warnings such as
a missing FFmpeg or writes being off leave it at 0.

Unlike the server, this command may print to stdout: it is not the MCP
transport.
"""

from __future__ import annotations

import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TextIO

from trackchat import __version__, desktop
from trackchat.errors import PluginError
from trackchat.models.status import LibraryStatus
from trackchat.runtime import Runtime
from trackchat.tools.status import library_status

Level = Literal["OK", "WARN", "FAIL", "INFO"]


@dataclass(frozen=True)
class Check:
    level: Level
    name: str
    detail: str


def _library_checks(status: LibraryStatus) -> list[Check]:
    checks: list[Check] = []
    if status.mode == "no_library":
        # The first hint is the adapter's message: where it looked, or why it can't open.
        why = status.hints[0] if status.hints else "no Rekordbox library found"
        checks.append(Check("FAIL", "library", why[:1].upper() + why[1:] + "."))
        checks.append(
            Check(
                "INFO",
                "library",
                f"If Rekordbox is installed, set db_path in {status.config_path} "
                "to the full path of its master.db.",
            )
        )
        return checks
    detail = f"{status.db_path}: {status.track_count} tracks, {status.playlist_count} playlists"
    if status.db_version:
        detail += f", Rekordbox {status.db_version}"
    if status.mode == "read_only_unknown_schema":
        checks.append(
            Check("WARN", "library", f"{detail}. Unknown schema, so the plugin stays read-only.")
        )
    else:
        checks.append(Check("OK", "library", detail))
    if status.rekordbox_running:
        checks.append(
            Check("INFO", "rekordbox", "Rekordbox is running: close it before applying changes.")
        )
    return checks


def _config_checks(status: LibraryStatus) -> list[Check]:
    if status.config_problem:
        return [
            Check(
                "WARN",
                "config",
                f"{status.config_path}: {status.config_problem}. Defaults are in use and "
                "writes are off.",
            )
        ]
    if status.writes_enabled:
        return [Check("OK", "config", f"Writes are on ({status.config_path}).")]
    return [
        Check(
            "INFO",
            "config",
            f"Writes are off. To allow changes, set writes_enabled = true in "
            f"{status.config_path} (create the file if it doesn't exist).",
        )
    ]


def _ffmpeg_check(which: Callable[[str], str | None]) -> Check:
    missing = [tool for tool in ("ffmpeg", "ffprobe") if which(tool) is None]
    if not missing:
        return Check("OK", "ffmpeg", "FFmpeg found.")
    return Check(
        "WARN",
        "ffmpeg",
        f"{' and '.join(missing)} not on PATH. Optional: only converting audio, or relinking "
        "to a re-encoded file, needs FFmpeg.",
    )


def _desktop_check(config_path: Path) -> Check | None:
    """Whether the Claude desktop app starts trackchat (FR-85). Silent without the app."""
    state, detail = desktop.connection_state(config_path)
    if state == "missing":
        return None
    levels: dict[str, Level] = {"on": "OK", "off": "INFO", "broken": "WARN"}
    level = levels[state]
    return Check(level, "desktop", detail)


def run_checks(
    rt: Runtime,
    which: Callable[[str], str | None] = shutil.which,
    desktop_config: Path | None = None,
) -> list[Check]:
    v = sys.version_info
    checks = [Check("OK", "python", f"Python {v.major}.{v.minor}.{v.micro}, plugin {__version__}")]
    try:
        status = library_status(rt)
    except PluginError as exc:
        checks.append(Check("FAIL", "library", f"Cannot open the library: {exc.message}"))
    except Exception as exc:  # report anything, never a traceback
        checks.append(Check("FAIL", "library", f"Cannot open the library: {exc}"))
    else:
        checks.extend(_library_checks(status))
        checks.extend(_config_checks(status))
    checks.append(_ffmpeg_check(which))
    if desktop_config is not None and (check := _desktop_check(desktop_config)):
        checks.append(check)
    return checks


def report(checks: list[Check], out: TextIO) -> int:
    for check in checks:
        out.write(f"[{check.level:<4}] {check.name:<9} {check.detail}\n")
    failed = any(c.level == "FAIL" for c in checks)
    out.write(
        "\nSetup is not complete: fix the FAIL lines above.\n"
        if failed
        else "\nReady. If trackchat's tools were missing, quit and reopen the Claude desktop app "
        "(or run /reload-plugins in Claude Code).\n"
    )
    return 1 if failed else 0


def main(out: TextIO | None = None) -> int:
    rt = Runtime()
    try:
        checks = run_checks(rt, desktop_config=desktop.default_config_path())
        return report(checks, out or sys.stdout)
    finally:
        rt.close()
