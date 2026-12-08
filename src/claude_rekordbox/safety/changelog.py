"""Local change log, `changes.jsonl` (spec §10.4, FR-56).

User data: it may hold titles and values because it is the undo history.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from claude_rekordbox.models.plan import ChangeEntry


def log_path(data_dir: Path) -> Path:
    return data_dir / "changes.jsonl"


def append(data_dir: Path, entry: ChangeEntry, details: dict[str, Any]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    record = {**entry.model_dump(mode="json"), **details}
    with log_path(data_dir).open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def read(data_dir: Path) -> list[ChangeEntry]:
    """All entries, newest first. Unreadable lines are skipped."""
    path = log_path(data_dir)
    if not path.exists():
        return []
    out: list[ChangeEntry] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            data = json.loads(line)
            out.append(ChangeEntry.model_validate({k: data[k] for k in ChangeEntry.model_fields}))
        except (ValueError, KeyError):
            continue
    out.reverse()
    return out
