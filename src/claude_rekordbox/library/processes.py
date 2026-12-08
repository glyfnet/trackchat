"""Is Rekordbox, or its background agent, running? (spec §6.1, D-22)."""

from __future__ import annotations

import psutil
from pyrekordbox.utils import get_rekordbox_pid


def rekordbox_running() -> bool:
    """pyrekordbox's own check: an exact match on the process name 'rekordbox'."""
    return bool(get_rekordbox_pid())


def agent_running() -> bool:
    """rekordboxAgent, which pyrekordbox's check does not match (Q-14)."""
    for proc in psutil.process_iter(["name"]):
        name = (proc.info.get("name") or "").lower()
        if name.startswith("rekordboxagent"):
            return True
    return False
