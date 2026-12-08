"""Plugin backups (spec §10.2 step 7). T3 only reads them; T7 creates them."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


def backups_dir(data_dir: Path) -> Path:
    return data_dir / "backups"


def latest_backup_time(data_dir: Path) -> datetime | None:
    """The newest backup's `created_at` from its backup.json, if any (FR-02)."""
    newest: datetime | None = None
    root = backups_dir(data_dir)
    if not root.is_dir():
        return None
    for meta in root.glob("*/backup.json"):
        try:
            created = datetime.fromisoformat(json.loads(meta.read_text())["created_at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if newest is None or created > newest:
            newest = created
    return newest
