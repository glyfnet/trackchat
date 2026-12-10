"""Native dialogs outside the chat (D-28, D-38).

A macOS `osascript` `display dialog` or a Windows `WScript.Shell.Popup`,
with Cancel as the default. Only the user can click them: Claude sees the
answer, never the window. Text is passed as literal strings, escaped for
AppleScript or PowerShell, so library values in a preview can't run code.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Sequence
from typing import Literal

Answer = Literal["yes", "no", "timeout", "unavailable"]
Runner = Callable[..., "subprocess.CompletedProcess[str]"]
TITLE = "TrackChat"
#: Seconds a dialog waits; below the desktop app's tool-call timeout.
TIMEOUT_S = 45


def _applescript(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _mac(lines: Sequence[str], yes: str, timeout: int, run: Runner) -> Answer:
    text = " & linefeed & ".join(_applescript(line) for line in lines)
    script = (
        f"display dialog ({text}) with title {_applescript(TITLE)} "
        f'buttons {{"Cancel", {_applescript(yes)}}} default button "Cancel" '
        f'cancel button "Cancel" with icon caution giving up after {timeout}'
    )
    done = run(
        ["osascript", "-e", "activate", "-e", script],
        capture_output=True,
        text=True,
        timeout=timeout + 15,
        check=False,
    )
    if done.returncode != 0:  # Cancel is AppleScript error -128
        return "no"
    if "gave up:true" in done.stdout:
        return "timeout"
    return "yes" if f"button returned:{yes}" in done.stdout else "no"


def _powershell(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _windows(lines: Sequence[str], timeout: int, run: Runner) -> Answer:
    text = " + [char]10 + ".join(_powershell(line) for line in lines) or "''"
    # 4 = Yes/No, 48 = warning icon, 256 = No is the default, 4096 = on top of other windows.
    script = (
        "$w = New-Object -ComObject WScript.Shell; "
        f"$r = $w.Popup(({text}), {timeout}, {_powershell(TITLE)}, 4 + 48 + 256 + 4096); "
        "Write-Output $r"
    )
    done = run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=timeout + 15,
        check=False,
    )
    code = done.stdout.strip()
    return {"6": "yes", "-1": "timeout"}.get(code, "no")  # type: ignore[return-value]


def confirm(
    lines: Sequence[str],
    yes: str,
    *,
    timeout: int = TIMEOUT_S,
    platform: str = sys.platform,
    run: Runner = subprocess.run,
) -> Answer:
    """Ask the user in a dialog; "yes" only for their click on `yes` (Yes on Windows)."""
    try:
        if platform == "darwin":
            return _mac(lines, yes, timeout, run)
        if platform == "win32":
            return _windows(lines, timeout, run)
    except FileNotFoundError:
        return "unavailable"
    except subprocess.TimeoutExpired:
        return "timeout"
    return "unavailable"
