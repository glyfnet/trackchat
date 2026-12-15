"""Cue settings in config.toml [cues] (FR-113, D-41)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from trackchat.config import CueSettings, load_config, save_cue_settings
from trackchat.core import cue_svg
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


def test_custom_colours_merge_save_and_go_back(tmp_path: Path) -> None:
    """FR-119: the user's colours over a scheme, saved, merged and dropped."""
    rt = Runtime(tmp_path, db_path=tmp_path / "none.db", unlock=False)
    (tmp_path / "config.toml").write_text(
        'writes_enabled = true\n\n[cues.custom_colours]\nIntro = "red"\n'
    )
    first = phrase_cues.save_cue_settings(
        rt, lead_in_bars=[16], custom_colours={"build": "Orange", "16 Bars Before": "yellow"}
    )
    # The hand-written subtable is replaced by the inline one: a single source.
    assert first.custom_colours == {"Intro": "red", "Build": "orange", "16 bars before": "yellow"}
    assert "| Build | orange |" in first.colour_table
    assert "| 16 bars before | yellow |" in first.colour_table
    assert "| 16 bars left | pink |" in first.colour_table  # the countdown keeps its own
    second = phrase_cues.save_cue_settings(rt, custom_colours={"intro": "scheme"})
    assert second.custom_colours == {"Build": "orange", "16 bars before": "yellow"}
    assert "| Intro | green |" in second.colour_table
    text = (tmp_path / "config.toml").read_text()
    assert text.startswith("writes_enabled = true") and "[cues.custom_colours]" not in text
    for bad in ({"solo": "red"}, {"build": "teal"}, {"0 bars left": "red"}):
        with pytest.raises(PluginError):
            phrase_cues.save_cue_settings(rt, custom_colours=bad)
    assert phrase_cues.get_cue_settings(rt).custom_colours == second.custom_colours
    rt.close()


def test_scheme_pictures(tmp_path: Path) -> None:
    """FR-120: each scheme and the colours in use come with an example as SVG."""
    rt = Runtime(tmp_path, db_path=tmp_path / "none.db", unlock=False)
    got = phrase_cues.list_cue_colour_schemes(
        rt, bars_left=[32, 16, 8], custom_colours={"drop": "aqua"}
    )
    assert got.in_use is not None and got.in_use.title.endswith("with your colours")
    for s in [*got.schemes, got.in_use]:
        root = ET.fromstring(s.svg)  # well-formed
        assert root.tag.endswith("svg")
        texts = [t.text for t in root.iter() if t.tag.endswith("text")]
        assert "8 bars left" in texts and "Drop" in texts
    assert cue_svg.HEX["aqua"] in got.in_use.svg
    assert {r.point: r.colour for r in got.in_use.rows}["Drop"] == "aqua"
    plain = phrase_cues.list_cue_colour_schemes(rt, svg=False)
    assert all(s.svg == "" for s in plain.schemes)
    rt.close()
