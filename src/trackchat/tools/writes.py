"""`enable_writes` and `disable_writes` (spec §8.4, FR-03, D-28).

Turning writes on needs the user's own click in a dialog that the server
opens on their computer, outside the chat: a native macOS dialog
(`osascript`) or a Windows message box (`WScript.Shell.Popup`). Claude can't
answer it, and its text is fixed, so nothing Claude passes appears in it.
MCP elicitation forms are not used: the client, not necessarily a person,
answers those. Turning writes off needs no confirmation.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from typing import Any, Literal

from trackchat.config import set_writes_enabled
from trackchat.errors import ErrorCode, PluginError
from trackchat.models.writes import WritesResult
from trackchat.runtime import Runtime

Answer = Literal["yes", "no", "timeout", "unavailable"]
#: Seconds the dialog waits; below the desktop app's tool-call timeout.
TIMEOUT_S = 45
TITLE = "TrackChat"
PROMPT_LINES = (
    "Claude is asking to turn on changes to your Rekordbox library.",
    "",
    "Each change is still shown to you as a preview to approve, and the library is "
    "backed up before every write. You can turn this off again at any time.",
    "",
    "Allow TrackChat to change your library?",
)
YES = "Turn on writes"

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def _mac(run: Runner) -> Answer:
    text = " & linefeed & ".join(f'"{line}"' for line in PROMPT_LINES)
    script = (
        f'display dialog ({text}) with title "{TITLE}" '
        f'buttons {{"Cancel", "{YES}"}} default button "Cancel" cancel button "Cancel" '
        f"with icon caution giving up after {TIMEOUT_S}"
    )
    done = run(
        ["osascript", "-e", "activate", "-e", script],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S + 15,
        check=False,
    )
    if done.returncode != 0:  # Cancel is AppleScript error -128
        return "no"
    if "gave up:true" in done.stdout:
        return "timeout"
    return "yes" if f"button returned:{YES}" in done.stdout else "no"


def _windows(run: Runner) -> Answer:
    text = "`n".join(PROMPT_LINES).replace('"', "'")
    # 4 = Yes/No, 48 = warning icon, 256 = No is the default, 4096 = on top of other windows.
    script = (
        "$w = New-Object -ComObject WScript.Shell; "
        f'$r = $w.Popup("{text}", {TIMEOUT_S}, "{TITLE}", 4 + 48 + 256 + 4096); '
        "Write-Output $r"
    )
    done = run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S + 15,
        check=False,
    )
    code = done.stdout.strip()
    return {"6": "yes", "-1": "timeout"}.get(code, "no")  # type: ignore[return-value]


def ask_user(platform: str = sys.platform, run: Runner = subprocess.run) -> Answer:
    """Ask the user, in a dialog outside the chat, whether to turn writes on."""
    try:
        if platform == "darwin":
            return _mac(run)
        if platform == "win32":
            return _windows(run)
    except FileNotFoundError:
        return "unavailable"
    except subprocess.TimeoutExpired:
        return "timeout"
    return "unavailable"


def _set(rt: Runtime, on: bool) -> str:
    try:
        return str(set_writes_enabled(rt.data_dir, on).path)
    except (OSError, ValueError) as exc:
        raise PluginError(ErrorCode.WRITE_FAILED, f"config.toml was not changed: {exc}") from exc


def enable_writes(rt: Runtime, ask: Callable[[], Answer] | None = None) -> WritesResult:
    state = rt.load_config()
    path = str(state.path)
    if state.problem:
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"{path}: {state.problem}. The user must fix the file before writes can be turned on",
        )
    if state.config.writes_enabled:
        return WritesResult(
            writes_enabled=True, outcome="unchanged", config_path=path, message="Writes are on."
        )
    answer = (ask or ask_user)()
    if answer == "yes":
        return WritesResult(
            writes_enabled=True,
            outcome="enabled",
            config_path=_set(rt, True),
            message="The user turned writes on. Changes still need a preview and apply_plan.",
        )
    fallback = "They can also run `trackchat writes on` in a terminal."
    outcomes: dict[str, tuple[Any, str]] = {
        "no": (
            "declined",
            "The user chose Cancel, so writes stay off. Don't ask again unless they ask.",
        ),
        "timeout": (
            "timed_out",
            f"Nobody answered the dialog within {TIMEOUT_S} seconds, so writes stay off. "
            "Ask the user to look for a TrackChat window and try again if they want. " + fallback,
        ),
        "unavailable": (
            "unavailable",
            "This computer can't show the confirmation dialog, so writes stay off. " + fallback,
        ),
    }
    outcome, message = outcomes[answer]
    return WritesResult(writes_enabled=False, outcome=outcome, config_path=path, message=message)


def disable_writes(rt: Runtime) -> WritesResult:
    state = rt.load_config()
    if state.problem or not state.config.writes_enabled:
        why = f" ({state.path} has a problem: {state.problem})" if state.problem else ""
        return WritesResult(
            writes_enabled=False,
            outcome="unchanged",
            config_path=str(state.path),
            message=f"Writes are already off{why}.",
        )
    return WritesResult(
        writes_enabled=False,
        outcome="disabled",
        config_path=_set(rt, False),
        message="Writes are off. Searching, checks and previews still work.",
    )
