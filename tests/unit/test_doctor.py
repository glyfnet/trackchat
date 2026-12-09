"""`trackchat doctor`, the setup check, and the setup hook (NFR-09)."""

from __future__ import annotations

import io
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from trackchat import __main__ as entry
from trackchat import doctor
from trackchat.library import processes
from trackchat.runtime import Runtime

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def no_processes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(processes, "rekordbox_running", lambda: False)
    monkeypatch.setattr(processes, "agent_running", lambda: False)
    # Never read the real desktop app's config from a test.
    monkeypatch.setenv("TRACKCHAT_DESKTOP_CONFIG", str(tmp_path / "no-app" / "config.json"))


@pytest.fixture
def rt(tmp_path: Path) -> Iterator[Runtime]:
    runtime = Runtime(tmp_path, db_path=tmp_path / "missing" / "master.db")
    yield runtime
    runtime.close()


def levels(checks: list[doctor.Check]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for c in checks:
        out.setdefault(c.name, []).append(c.level)
    return out


def test_no_library_fails(rt: Runtime) -> None:
    checks = doctor.run_checks(rt, which=lambda _: "/bin/x")
    got = levels(checks)
    assert got["python"] == ["OK"]
    assert got["library"] == ["FAIL", "INFO"]
    assert got["config"] == ["INFO"] and got["ffmpeg"] == ["OK"]
    out = io.StringIO()
    assert doctor.report(checks, out) == 1
    assert "not complete" in out.getvalue()
    assert "missing" in out.getvalue()  # says where it looked


def test_missing_ffmpeg_is_only_a_warning() -> None:
    check = doctor._ffmpeg_check(lambda tool: None if tool == "ffprobe" else "/bin/ffmpeg")
    assert check.level == "WARN" and "ffprobe" in check.detail and "ffmpeg " not in check.detail
    out = io.StringIO()
    assert doctor.report([check], out) == 0
    assert "Ready" in out.getvalue()


def test_config_problem_is_a_warning(rt: Runtime) -> None:
    (rt.data_dir / "config.toml").write_text("nope = 1\n")
    got = levels(doctor.run_checks(rt, which=lambda _: None))
    assert got["config"] == ["WARN"]


def test_unexpected_error_is_reported(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_: Runtime) -> None:
        raise RuntimeError("bad key")

    monkeypatch.setattr(doctor, "library_status", boom)
    checks = doctor.run_checks(rt, which=lambda _: None)
    assert any(c.level == "FAIL" and "bad key" in c.detail for c in checks)


def test_entry_point_runs_doctor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "config.toml").write_text(f'db_path = "{(tmp_path / "x.db").as_posix()}"\n')
    monkeypatch.setenv("TRACKCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["trackchat", "doctor"])
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 1
    assert "[FAIL] library" in capsys.readouterr().out


def test_entry_point_rejects_unknown_args(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["trackchat", "nope"])
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "usage" in captured.err
