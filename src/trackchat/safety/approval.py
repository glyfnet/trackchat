"""The user's approval of every write, in a window outside the chat (FR-109, D-38).

`apply_plan` shows the stored plan, as the server made it, in a native
dialog and writes only on the user's click on **Apply**. Claude can call
`apply_plan`, but can't answer the dialog, so a plan the user hasn't seen
can't reach the library, whatever the chat said. The preview is built from
the stored plan, never from text Claude passes to `apply_plan`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from trackchat import dialogs
from trackchat.models.plan import Change
from trackchat.safety.plans import StoredPlan

YES = "Apply"
#: Change lines shown before "...and N more".
SHOWN = 8
LINE_CHARS = 110


@dataclass(frozen=True)
class Counts:
    add: int = 0
    change: int = 0
    remove: int = 0


def _items(c: Change) -> Counts:
    after = c.after
    if isinstance(after, str):
        word = after.strip().lower()
        if word.startswith(("removed", "deleted")):
            n = len(c.before) if isinstance(c.before, list) and c.before else 1
            return Counts(remove=n)
        if word.startswith(("created", "imported", "add to")):
            return Counts(add=1)
        return Counts(change=1)
    if isinstance(after, list):
        add = sum(1 for a in after if str(a).startswith("+ "))
        remove = sum(1 for a in after if str(a).startswith(("- ", "kept:")))
        return Counts(add, len(after) - add - remove, remove)
    return Counts(change=1)


def count_items(changes: Sequence[Change]) -> Counts:
    """Items added, changed and removed (cues, tags, playlist entries, tracks)."""
    total = Counts()
    for c in changes:
        n = _items(c)
        total = Counts(total.add + n.add, total.change + n.change, total.remove + n.remove)
    return total


def _short(value: Any) -> str:
    if value is None:
        return "none"
    if isinstance(value, list):
        return "; ".join(str(v) for v in value) or "none"
    return str(value)


def _line(c: Change) -> str:
    before = "" if c.before is None else f"{_short(c.before)} -> "
    text = f"{c.label} ({c.field}): {before}{_short(c.after)}"
    return text if len(text) <= LINE_CHARS else text[: LINE_CHARS - 3] + "..."


def preview_lines(stored: StoredPlan) -> list[str]:
    """The dialog's text: the summary, the counts, removals first, then the question."""
    plan = stored.plan
    changes = stored.all_changes
    n = count_items(changes)
    lines = ["Claude is asking to change your Rekordbox library:", "", plan.summary, ""]
    parts = [f"{n.add} added"] if n.add else []
    parts += [f"{n.change} changed"] if n.change else []
    parts += [f"{n.remove} REMOVED"] if n.remove else []
    lines.append(f"{plan.affected_count} track(s) or item(s): " + (", ".join(parts) or "no items"))
    if n.remove:
        lines.append(
            "Removed cues, tags, playlist entries or tracks come back only from the backup."
        )
    if plan.needs_file_delete_confirmation:
        lines.append("Audio FILES will be deleted from disk.")
    lines.append("")
    ordered = sorted(changes, key=lambda c: _items(c).remove == 0)  # removals first
    lines += [_line(c) for c in ordered[:SHOWN]]
    if len(changes) > SHOWN:
        lines.append(f"...and {len(changes) - SHOWN} more (listed in the chat).")
    lines += ["", "The library is backed up first. Apply this change?"]
    return lines


def ask(stored: StoredPlan) -> dialogs.Answer:
    """Show the plan in a dialog; "yes" only for the user's click on Apply."""
    return dialogs.confirm(preview_lines(stored), YES)
