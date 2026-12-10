"""Shared test set-up."""

from __future__ import annotations

import pytest

from trackchat.tools import safety


@pytest.fixture(autouse=True)
def user_approves(monkeypatch: pytest.MonkeyPatch) -> None:
    """apply_plan's approval window (D-38): the user clicks Apply, unless a test says not."""
    monkeypatch.setattr(safety, "approve", lambda stored: "yes")
