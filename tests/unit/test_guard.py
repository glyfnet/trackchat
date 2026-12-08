"""hooks/guard.py, the PreToolUse guard (D-21, FR-57)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from claude_rekordbox.config import DATA_DIR_ENV, default_data_dir

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "hooks" / "guard.py"


def run(event: dict[str, object], data: Path) -> subprocess.CompletedProcess[str]:
    env = {"CLAUDE_REKORDBOX_DATA_DIR": str(data), "PATH": "", "HOME": str(Path.home())}
    if sys.platform == "win32":
        import os

        env.update(
            {
                k: os.environ[k]
                for k in (
                    "SYSTEMROOT",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "USERPROFILE",
                    "HOMEDRIVE",
                    "HOMEPATH",
                )
                if k in os.environ
            }
        )
    return subprocess.run(
        [sys.executable, str(GUARD)],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


@pytest.fixture
def data(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    return d


def test_blocks_config_edit(data: Path) -> None:
    r = run({"tool_name": "Edit", "tool_input": {"file_path": str(data / "config.toml")}}, data)
    assert r.returncode == 2 and "rekordbox plugin" in r.stderr


def test_blocks_backup_write(data: Path) -> None:
    target = data / "backups" / "x" / "master.db"
    r = run({"tool_name": "Write", "tool_input": {"file_path": str(target)}}, data)
    assert r.returncode == 2


def test_blocks_library_db_from_config_db_path(data: Path, tmp_path: Path) -> None:
    lib = tmp_path / "lib"
    (data / "config.toml").write_text(f'db_path = "{(lib / "master.db").as_posix()}"\n')
    for name in ("master.db", "master.db-wal", "masterPlaylists6.xml"):
        r = run({"tool_name": "Write", "tool_input": {"file_path": str(lib / name)}}, data)
        assert r.returncode == 2, name
    other = run({"tool_name": "Write", "tool_input": {"file_path": str(lib / "notes.txt")}}, data)
    assert other.returncode == 0


def test_allows_unrelated_files(data: Path, tmp_path: Path) -> None:
    for path in (tmp_path / "x.py", tmp_path / "tests" / "fixtures" / "master.db"):
        r = run({"tool_name": "Edit", "tool_input": {"file_path": str(path)}}, data)
        assert r.returncode == 0, path
    assert run({"tool_name": "Read", "tool_input": {"file_path": str(data)}}, data).returncode == 0


def test_bash(data: Path) -> None:
    def bash(cmd: str) -> int:
        return run({"tool_name": "Bash", "tool_input": {"command": cmd}}, data).returncode

    assert bash(f"echo 'writes_enabled = true' >> '{data}/config.toml'") == 2
    assert bash("sed -i '' 's/false/true/' config.toml # writes_enabled") == 2
    assert bash(f"rm -rf {data}/backups") == 2
    home_lib = Path.home() / "Library" / "Pioneer" / "rekordbox"
    assert bash(f"sqlite3 '{home_lib}/master.db' 'delete from x'") == 2
    assert bash("ls ~/Library/Pioneer/rekordbox/master.db") == 2
    assert bash("cp tests/fixtures/master.db /tmp/x.db") == 0
    assert bash("make check") == 0


def test_bad_input_is_allowed(data: Path) -> None:
    r = subprocess.run(
        [sys.executable, str(GUARD)], input="not json", capture_output=True, text=True, check=False
    )
    assert r.returncode == 0


def test_data_dir_matches_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """The guard's stdlib copy of the data folder must equal platformdirs' answer."""
    monkeypatch.delenv(DATA_DIR_ENV, raising=False)
    sys.path.insert(0, str(GUARD.parent))
    try:
        import guard

        assert guard.data_dir() == default_data_dir()
    finally:
        sys.path.remove(str(GUARD.parent))
