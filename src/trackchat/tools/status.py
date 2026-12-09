"""`get_library_status` (spec §8.1, FR-01 to FR-03, NFR-10)."""

from __future__ import annotations

from trackchat import __version__
from trackchat.errors import ErrorCode, PluginError
from trackchat.library import processes
from trackchat.library.session import LibraryInfo
from trackchat.models.status import LibraryStatus, Mode
from trackchat.runtime import Runtime
from trackchat.safety.backup import latest_backup_time


def decide_mode(*, found: bool, schema_ok: bool, writes_enabled: bool) -> Mode:
    if not found:
        return "no_library"
    if not schema_ok:
        return "read_only_unknown_schema"
    return "read_write" if writes_enabled else "read_only"


def library_status(rt: Runtime) -> LibraryStatus:
    """Runs on the library thread. Never raises for an expected problem."""
    state = rt.load_config()
    info: LibraryInfo | None = None
    problem: str | None = None
    try:
        info = rt.library(state).info()
    except PluginError as exc:
        if exc.code is not ErrorCode.LIBRARY_NOT_FOUND:
            raise
        problem = exc.message

    issues = list(info.schema_issues) if info else []
    unparsed: int | None = None
    if info and not issues:
        unparsed = rt.library(state).index().unparsed_keys
    mode = decide_mode(
        found=info is not None, schema_ok=not issues, writes_enabled=state.writes_enabled
    )
    hints: list[str] = []
    if problem:
        hints.append(problem)
        hints.append(f"Set db_path in {state.path} to point at master.db.")
    if state.problem:
        hints.append(f"{state.problem}. Writes stay off until it is fixed.")
    elif mode == "read_only":
        hints.append(
            "Writes are off. To allow changes, the user can ask to turn on writes "
            "(enable_writes asks them in a dialog on their computer) or run "
            "`trackchat writes on` in a terminal."
        )
    if issues:
        hints.append("Unknown Rekordbox schema: the plugin is read-only for this library.")

    running = processes.rekordbox_running()
    agent = processes.agent_running()
    if running:
        hints.append("Rekordbox is running: changes can be planned but not applied.")
    if agent:
        hints.append("rekordboxAgent is running; applying changes will carry a warning.")

    return LibraryStatus(
        mode=mode,
        db_path=str(info.db_path) if info else None,
        rekordbox_running=running,
        rekordbox_agent_running=agent,
        writes_enabled=state.writes_enabled and mode == "read_write",
        config_path=str(state.path),
        config_problem=state.problem,
        db_version=info.db_version if info else None,
        track_count=info.track_count if info else None,
        playlist_count=info.playlist_count if info else None,
        last_backup=latest_backup_time(rt.data_dir),
        schema_issues=issues,
        unparsed_keys=unparsed,
        hints=hints,
        server_version=__version__,
    )
