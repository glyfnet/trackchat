---
name: setup
description: Set up or troubleshoot the rekordbox plugin. Checks the prerequisites (uv, and optionally FFmpeg), installs the plugin's Python dependencies, finds the Rekordbox library and explains how to turn on writes. Use when the user asks to install, set up or check the rekordbox plugin, or when its tools are missing or fail to start.
---

# Set up the plugin (NFR-09, FR-01, FR-03)

Get the plugin from installed to working, then report what is left for the
user to do. This skill reads only: it installs Python packages into the
plugin's own folder, and never changes the Rekordbox library or the
plugin's config.

Tools: `get_library_status` (if available)

## Before you start: what the user installs themselves

Tell the user these up front, in one short list, before running anything:

- **uv** (required). It fetches Python and every Python dependency. Install
  it with `brew install uv` or
  `curl -LsSf https://astral.sh/uv/install.sh | sh` on macOS, or
  `winget install --id=astral-sh.uv -e` on Windows. Restart Claude Code
  afterwards so it is on PATH.
- **Rekordbox 6 or 7**, opened at least once so it has created its library.
- **FFmpeg** (optional), only for converting audio or relinking tracks to
  re-encoded files: `brew install ffmpeg` on macOS,
  `winget install --id=Gyan.FFmpeg -e` on Windows.

## Steps

1. Run `uv --version`. If it fails, show the uv install commands above and
   stop: the rest needs uv. Don't install uv yourself unless the user asks
   you to.
2. Install the dependencies and check the setup with this one command (the
   same command the plugin uses to start its server, plus `doctor`). The
   first run takes up to a minute while uv downloads Python and packages:

   ```sh
   UV_PROJECT_ENVIRONMENT="${CLAUDE_PLUGIN_DATA}/venv" uv run --project "${CLAUDE_PLUGIN_ROOT}" --frozen --no-dev --quiet claude-rekordbox doctor
   ```

   If uv itself fails (network, a proxy, disk space), show its error and
   stop.
3. Explain each line of the report in plain words:
   - `FAIL library`: Rekordbox isn't installed, hasn't been opened yet, or
     keeps its library somewhere else. The user can set
     `db_path = "<full path to master.db>"` in the config file the report
     names.
   - `WARN ffmpeg`: fine unless they want to convert audio.
   - `INFO config` about writes: reading works now. To allow changes the
     user sets `writes_enabled = true` in the config file themselves.
     **Don't create or edit that file for them**, even if asked: only the
     user may turn writes on, and a guard hook blocks it.
   - `INFO rekordbox` running: planning works; close Rekordbox to apply.
4. If the report ends with "Ready" and the plugin's tools were missing in
   this session, ask the user to run `/reload-plugins` (or restart Claude
   Code). Then call `get_library_status` if it is available to confirm the
   server is up.
5. Finish with what they can try, for example "find unplayed tracks over
   125 BPM" or `/rekordbox:health-check`.
