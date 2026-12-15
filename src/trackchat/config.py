"""User configuration: `<data_dir>/config.toml` (spec §5, D-11).

Re-read on every call that depends on it, so turning writes on needs no
restart. An invalid file never crashes the server: the defaults are used,
writes stay off, and the problem is reported by `get_library_status`.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from platformdirs import user_data_dir
from pydantic import BaseModel, ConfigDict, Field, ValidationError

APP_NAME = "trackchat"
#: Overrides the data folder (tests, or users who want it elsewhere).
DATA_DIR_ENV = "TRACKCHAT_DATA_DIR"


MemoryCues = Literal["every_phrase", "sections"]
LeadInTo = Literal["hot_cues", "every_phrase"]
CUE_SECTIONS = ("verse", "build", "drop", "breakdown", "chorus", "bridge")


class CueSettings(BaseModel):
    """`[cues]` in config.toml: the user's cue choices for every chat (FR-113, D-41).

    Names of schemes and patterns are checked where they are used, so a typo
    here never turns writes off."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    hot_cue_pattern: str | None = None  # None: hot_cue_patterns.DEFAULT_PATTERN
    colour_scheme: str | None = None  # None: cue_colour_scheme, else the default
    memory_cues: MemoryCues = "every_phrase"
    bars_left: list[int] = Field(default=[32, 16], max_length=8)
    #: Memory cues this many bars before each hot cue point; [] for none (FR-115).
    lead_in_bars: list[int] = Field(default=[32, 16], max_length=4)
    #: Lead-ins go before each hot cue point, or before every phrase change (FR-116).
    lead_in_to: LeadInTo = "hot_cues"
    #: False: no memory cue where a hot cue is or will be (FR-116).
    memory_at_hot_cues: bool = True
    #: The user's colours over the scheme: point, "N bars left" or "N bars
    #: before" -> colour, for memory and hot cues alike (FR-119, D-45).
    custom_colours: dict[str, str] = Field(default_factory=dict)
    #: For memory_cues "sections".
    sections: list[str] = Field(default=["build", "drop", "breakdown", "chorus"])
    intro_end: bool = True


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    writes_enabled: bool = False
    db_path: str | None = None
    backup_keep: int = Field(default=20, ge=1, le=1000)
    bulk_threshold: int = Field(default=50, ge=1)
    page_size: int = Field(default=50, ge=1, le=200)
    bpm_tolerance_pct: float = Field(default=6.0, ge=0, le=50)
    plan_ttl_minutes: int = Field(default=15, ge=1, le=1440)
    debug_log: bool = False
    #: Where extract_zip puts downloaded tracks; default ~/Music/TrackChat Imports.
    import_folder: str | None = None
    #: The cue colour scheme used when a call doesn't name one (FR-107).
    cue_colour_scheme: str = "mix_zones"
    cues: CueSettings = CueSettings()


@dataclass(frozen=True)
class ConfigState:
    config: Config
    path: Path
    #: Why the file was rejected, or None. When set, `config` holds the defaults.
    problem: str | None = None

    @property
    def writes_enabled(self) -> bool:
        return self.problem is None and self.config.writes_enabled


def default_data_dir() -> Path:
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override).expanduser()
    return Path(user_data_dir(APP_NAME, appauthor=False))


def load_config(data_dir: Path) -> ConfigState:
    path = data_dir / "config.toml"
    if not path.exists():
        return ConfigState(Config(), path)
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return ConfigState(Config(), path, f"cannot read config.toml: {exc}")
    # TOML integers are fine where a float is expected.
    if isinstance(raw.get("bpm_tolerance_pct"), int) and not isinstance(
        raw["bpm_tolerance_pct"], bool
    ):
        raw["bpm_tolerance_pct"] = float(raw["bpm_tolerance_pct"])
    try:
        return ConfigState(Config.model_validate(raw), path)
    except ValidationError as exc:
        issues = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'file'}: {err['msg']}"
            for err in exc.errors()
        )
        return ConfigState(Config(), path, f"invalid config.toml: {issues}")


_WRITES_LINE = re.compile(r"^[ \t]*writes_enabled[ \t]*=.*$", re.MULTILINE)


def set_writes_enabled(data_dir: Path, on: bool) -> ConfigState:
    """Set `writes_enabled` in config.toml, keeping every other line (D-28, FR-03).

    Only the user may call this: `trackchat writes on|off`, or `enable_writes`
    after the user confirmed in a dialog outside the chat. A file that was
    already invalid is left alone, and a change that would make it invalid is
    undone.
    """
    state = load_config(data_dir)
    if state.problem:
        raise ValueError(f"{state.path}: {state.problem}. Fix the file first.")
    path = state.path
    old = path.read_text(encoding="utf-8") if path.exists() else None
    line = f"writes_enabled = {'true' if on else 'false'}"
    if old is None:
        new = line + "\n"
    elif _WRITES_LINE.search(old):
        new = _WRITES_LINE.sub(line, old, count=1)
    else:
        new = (old if old.endswith("\n") or not old else old + "\n") + line + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(new, encoding="utf-8")
    os.replace(tmp, path)
    after = load_config(data_dir)
    if after.problem or after.config.writes_enabled != on:
        if old is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(old, encoding="utf-8")
        raise ValueError(f"could not set writes_enabled in {path}; the file was left as it was")
    return after


_TABLE = re.compile(r"^[ \t]*\[([^\]]+)\][ \t]*(#.*)?$")


def _toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, dict):  # an inline table, keys quoted
        return (
            "{ "
            + ", ".join(f"{_toml_value(k)} = {_toml_value(v)}" for k, v in value.items())
            + " }"
            if value
            else "{}"
        )
    raise TypeError(f"no TOML for {value!r}")


def _without_cues_table(text: str) -> str:
    out: list[str] = []
    skipping = False
    for line in text.splitlines(keepends=True):
        m = _TABLE.match(line)
        if m:
            name = m.group(1).strip()
            skipping = name == "cues" or name.startswith("cues.")
        if not skipping:
            out.append(line)
    return "".join(out).rstrip("\n") + ("\n" if out else "")


def save_cue_settings(data_dir: Path, settings: CueSettings) -> ConfigState:
    """Replace the `[cues]` table in config.toml, keeping every other line
    (D-41). Writes and the other settings can't change here: a result that
    differs anywhere but `cues` is undone, as is one that doesn't parse."""
    state = load_config(data_dir)
    if state.problem:
        raise ValueError(f"{state.path}: {state.problem}. Fix the file first.")
    path = state.path
    old = path.read_text(encoding="utf-8") if path.exists() else None
    table = "[cues]\n" + "".join(
        f"{key} = {_toml_value(value)}\n"
        for key, value in settings.model_dump(exclude_none=True).items()
    )
    base = _without_cues_table(old or "")
    new = (base + "\n" if base else "") + table
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(new, encoding="utf-8")
    os.replace(tmp, path)
    after = load_config(data_dir)
    same_rest = after.config.model_copy(update={"cues": state.config.cues}) == state.config
    if after.problem or after.config.cues != settings or not same_rest:
        if old is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(old, encoding="utf-8")
        raise ValueError(f"could not save the cue settings in {path}; the file was left as it was")
    return after
