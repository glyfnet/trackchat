"""The approval window's preview and dialog text (FR-109, D-38)."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from typing import Any

from trackchat import dialogs
from trackchat.models.plan import Change
from trackchat.safety import approval
from trackchat.safety.plans import StoredPlan, make_plan


def _stored(changes: list[Change], delete_files: bool = False) -> StoredPlan:
    plan = make_plan(
        kind="cues",
        summary="Remove 3 cue(s) from 2 track(s)",
        changes=changes,
        affected_count=2,
        page_size=50,
        ttl_minutes=15,
        bulk_threshold=50,
        writes_enabled=True,
        needs_file_delete_confirmation=delete_files,
    )
    return StoredPlan(plan, None, "prb", lambda db: None, changes, datetime.now(UTC))  # type: ignore[arg-type,return-value]


def test_counts_cover_every_change_shape() -> None:
    changes = [
        Change(label="a", field="cues", before=["x", "y"], after="removed"),
        Change(label="b", field="cues", after=["+ hot cue A Intro", "- hot cue B x", "colour z"]),
        Change(label="c", field="cues", before=["dup"], after=["kept: hot cue A"]),
        Change(label="d", field="genre", before="House", after="Techno"),
        Change(label="e", field="playlist", after="created"),
    ]
    assert approval.count_items(changes) == approval.Counts(add=2, change=2, remove=4)


def test_preview_puts_removals_first_and_caps_lines() -> None:
    changes = [Change(label=f"t{i}", field="genre", before="A", after="B") for i in range(12)]
    changes.append(Change(label="gone", field="cues", before=["c" * 300], after="removed"))
    lines = approval.preview_lines(_stored(changes, delete_files=True))
    text = "\n".join(lines)
    assert "Remove 3 cue(s) from 2 track(s)" in text
    assert "12 changed, 1 REMOVED" in text and "Audio FILES" in text
    gone = next(i for i, line in enumerate(lines) if line.startswith("gone (cues)"))
    assert gone < next(i for i, line in enumerate(lines) if line.startswith("t0 "))
    assert len(lines[gone]) <= approval.LINE_CHARS
    assert "...and 5 more (listed in the chat)." in lines


class _Run:
    def __init__(self, stdout: str) -> None:
        self.stdout, self.argv = stdout, [""]

    def __call__(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        self.argv = argv
        return subprocess.CompletedProcess(argv, 0, self.stdout, "")


def test_quotes_in_library_values_stay_text() -> None:
    lines = ['DJ "X" \\ It\'s $(rm -rf ~) `x`']
    mac = _Run("button returned:Apply, gave up:false")
    assert dialogs.confirm(lines, "Apply", platform="darwin", run=mac) == "yes"
    assert '"DJ \\"X\\" \\\\ It\'s $(rm -rf ~) `x`"' in mac.argv[-1]
    win = _Run("6")
    assert dialogs.confirm(lines, "Apply", platform="win32", run=win) == "yes"
    assert "'DJ \"X\" \\ It''s $(rm -rf ~) `x`'" in win.argv[-1]
