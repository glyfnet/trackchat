"""config.toml loading (spec §5): defaults, validation, never crashing."""

from pathlib import Path

import pytest

from claude_rekordbox.config import DATA_DIR_ENV, Config, default_data_dir, load_config


def write(tmp_path: Path, text: str) -> None:
    (tmp_path / "config.toml").write_text(text, encoding="utf-8")


def test_missing_file_gives_defaults(tmp_path: Path) -> None:
    state = load_config(tmp_path)
    assert state.config == Config()
    assert state.problem is None
    assert state.writes_enabled is False
    assert state.path == tmp_path / "config.toml"


def test_valid_file(tmp_path: Path) -> None:
    write(tmp_path, 'writes_enabled = true\npage_size = 20\nbpm_tolerance_pct = 4\ndb_path = "x"\n')
    state = load_config(tmp_path)
    assert state.problem is None
    assert state.writes_enabled
    assert state.config.page_size == 20
    assert state.config.bpm_tolerance_pct == 4.0
    assert state.config.db_path == "x"


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("writes_enabled = tru", "cannot read"),
        ("unknown_key = 1", "unknown_key"),
        ('writes_enabled = "true"', "writes_enabled"),
        ("page_size = 0", "page_size"),
        ("bpm_tolerance_pct = true", "bpm_tolerance_pct"),
    ],
)
def test_invalid_file_turns_writes_off(tmp_path: Path, text: str, fragment: str) -> None:
    write(tmp_path, "writes_enabled = true\n" + text if "writes_enabled" not in text else text)
    state = load_config(tmp_path)
    assert state.problem is not None and fragment in state.problem
    assert state.writes_enabled is False
    assert state.config == Config()


def test_data_dir_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DATA_DIR_ENV, str(tmp_path))
    assert default_data_dir() == tmp_path
    monkeypatch.delenv(DATA_DIR_ENV)
    assert default_data_dir().name == "claude-rekordbox"
