"""Cue settings in config.toml [cues] (FR-113, D-41)."""

from __future__ import annotations

from pathlib import Path

import pytest

from trackchat.config import CueSettings, load_config, save_cue_settings
from trackchat.errors import PluginError
from trackchat.runtime import Runtime
from trackchat.tools import phrase_cues


def test_save_keeps_every_other_line(tmp_path: Path) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text("# mine\nwrites_enabled = true\nbackup_keep = 7\n\n[cues]\nintro_end = false\n")
    saved = save_cue_settings(
        tmp_path, CueSettings(hot_cue_pattern="four_jobs", bars_left=[64, 16])
    )
    text = cfg.read_text()
    assert text.startswith("# mine\nwrites_enabled = true\nbackup_keep = 7\n")
    assert text.count("[cues]") == 1 and 'hot_cue_pattern = "four_jobs"' in text
    assert saved.config.writes_enabled and saved.config.backup_keep == 7
    assert saved.config.cues.bars_left == [64, 16] and saved.config.cues.intro_end is True
    assert load_config(tmp_path).config.cues == saved.config.cues


def test_save_refuses_a_broken_file(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text("writes_enabled = maybe\n")
    with pytest.raises(ValueError):
        save_cue_settings(tmp_path, CueSettings())
    assert (tmp_path / "config.toml").read_text() == "writes_enabled = maybe\n"


def test_tool_checks_names_and_changes_only_what_is_given(tmp_path: Path) -> None:
    rt = Runtime(tmp_path, db_path=tmp_path / "none.db", unlock=False)
    with pytest.raises(PluginError):
        phrase_cues.save_cue_settings(rt, hot_cue_pattern="nope")
    with pytest.raises(PluginError):
        phrase_cues.save_cue_settings(rt, sections=["solo"])  # type: ignore[list-item]
    assert not (tmp_path / "config.toml").exists()
    first = phrase_cues.save_cue_settings(rt, hot_cue_pattern="six_sections")
    second = phrase_cues.save_cue_settings(rt, colour_scheme="energy", memory_cues="sections")
    third = phrase_cues.save_cue_settings(rt, lead_in_bars=[])
    assert third.lead_in_bars == [] and second.lead_in_bars == [32, 16]
    assert third.colour_scheme == "energy"  # unchanged
    fourth = phrase_cues.save_cue_settings(
        rt, hot_cue_pattern="groove_bank", lead_in_to="every_phrase", memory_at_hot_cues=False
    )
    assert (fourth.lead_in_to, fourth.memory_at_hot_cues) == ("every_phrase", False)
    assert (third.lead_in_to, third.memory_at_hot_cues) == ("hot_cues", True)
    assert fourth.lead_in_bars == []  # unchanged
    phrase_cues.save_cue_settings(rt, hot_cue_pattern="six_sections")
    assert (second.hot_cue_pattern, second.colour_scheme) == ("six_sections", "energy")
    assert first.memory_cues == "every_phrase" and second.memory_cues == "sections"
    got = phrase_cues.get_cue_settings(rt)
    assert got.hot_cue_pattern == "six_sections" and got.config_path.endswith("config.toml")
    assert phrase_cues.list_hot_cue_patterns(rt).current == "six_sections"
    assert phrase_cues.list_cue_colour_schemes(rt).current == "energy"
    rt.close()
