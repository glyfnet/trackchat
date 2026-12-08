"""`get_library_status` output (spec §8.1)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

Mode = Literal["read_only", "read_write", "read_only_unknown_schema", "no_library"]


class LibraryStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Mode
    db_path: str | None
    rekordbox_running: bool
    rekordbox_agent_running: bool
    writes_enabled: bool
    config_path: str | None
    #: Why config.toml was rejected; the defaults are in use and writes are off.
    config_problem: str | None
    db_version: str | None
    track_count: int | None
    playlist_count: int | None
    last_backup: datetime | None
    schema_issues: list[str]
    #: Tracks whose key spelling could not be parsed; they never match key filters.
    unparsed_keys: int | None
    #: Plain-language next steps for the user (enable writes, close Rekordbox, ...).
    hints: list[str]
    server_version: str
