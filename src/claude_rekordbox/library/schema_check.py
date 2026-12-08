"""Check that the open database has the schema the plugin relies on (spec §6.2)."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from claude_rekordbox.library.required_schema import REQUIRED


def check_schema(engine: Engine) -> list[str]:
    """Return human-readable problems; an empty list means the schema is usable.

    Uses PRAGMA table_info rather than SQLAlchemy reflection, which warns
    about Rekordbox's column types.
    """
    issues: list[str] = []
    with engine.connect() as conn:
        tables = {
            r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
        }
        for table, columns in REQUIRED.items():
            if table not in tables:
                issues.append(f"missing table {table}")
                continue
            present = {r[1] for r in conn.execute(text(f'PRAGMA table_info("{table}")'))}
            issues += [f"missing column {table}.{c}" for c in columns if c not in present]
        if not issues:
            row = conn.execute(
                text("SELECT 1 FROM agentRegistry WHERE registry_id = 'localUpdateCount'")
            ).first()
            if row is None:
                issues.append("agentRegistry has no localUpdateCount row")
    return issues
