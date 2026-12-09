---
name: setup
description: Set up or troubleshoot TrackChat in the Claude desktop app. Gives the user the terminal commands that install the TrackChat server and connect it to the desktop app, then checks that its tools work and finds the Rekordbox library. Use when the user asks to install, set up or check TrackChat, or when its tools are missing or fail.
---

# Set up TrackChat (NFR-09, FR-01, FR-03, FR-85)

Get TrackChat from nothing to working in the desktop app's chat, then say
what is left for the user to do. You can't run commands on the user's
computer from chat: the user runs them in a terminal, and you check the
result through TrackChat's tools. This skill never changes the Rekordbox
library. It changes TrackChat's config only through `enable_writes`, which
the user confirms in a dialog on their computer.

Tools: `get_library_status`, `enable_writes` (if available)

## 1. Is TrackChat already connected?

If `get_library_status` is available, call it and skip to step 3. If it
isn't (no TrackChat tools in this chat), go to step 2.

**Never ask for folder or file access to reach Rekordbox**, and never
suggest the user add the Rekordbox folder to a project. TrackChat's server
reads the library itself. Working on the database file directly bypasses
the preview, the backup and the Rekordbox-running check, and the file is
encrypted anyway. A project's own folder is unrelated: it only decides
where files such as exported playlists are saved.

If the server is installed but its tools are missing from this chat:

- The chat may be in a mode that works on local files instead of using
  connectors. Ask the user to start a normal chat.
- In the message box, the **+** (connectors) menu lists `trackchat`. Ask
  the user to check it is switched on for this chat or project.
- Then they start a new chat. If the tools are still missing, go to the
  log step at the end of step 3.

## 2. Install and connect it

Tell the user, in one short list, what they install themselves:

- **uv** (required). It installs Python and every package TrackChat needs.
  macOS: `brew install uv`, or
  `curl -LsSf https://astral.sh/uv/install.sh | sh`. Windows:
  `winget install --id=astral-sh.uv -e`. Then open a new terminal window.
- **Rekordbox 6 or 7**, opened at least once so it has created its library.
- **FFmpeg** (optional), only for converting audio or relinking tracks to
  re-encoded files: `brew install ffmpeg` or
  `winget install --id=Gyan.FFmpeg -e`.

Then give them these commands to paste into Terminal (macOS) or PowerShell
(Windows), in one block:

```sh
uv tool install git+https://github.com/glyfnet/trackchat
trackchat doctor
trackchat desktop install
```

Explain what they do: the first downloads TrackChat into uv's tools
folder; the second checks that it finds the Rekordbox library; the third
adds a `trackchat` entry to the desktop app's local MCP servers, after
saving a copy of the app's config file. If `trackchat` isn't found after
the first command, they run `uv tool update-shell`, open a new terminal
window and try again.

Ask them to paste what `trackchat doctor` printed if any line says `FAIL`,
then to **quit the desktop app completely** (macOS: Claude > Quit;
Windows: right-click the tray icon > Quit), open it again and come back to
a new chat. Stop here until they do.

## 3. Explain the status

From `get_library_status`, or from a pasted `trackchat doctor` report:

- No library found: Rekordbox isn't installed, hasn't been opened yet, or
  keeps its library somewhere else. The user can set
  `db_path = "<full path to master.db>"` in the config file the status
  names.
- FFmpeg missing: fine unless they want to convert audio.
- Writes off: reading works now. Ask whether they want to allow changes.
  If yes, tell them a TrackChat dialog will open on their computer, then
  call `enable_writes`; only their click turns writes on. **Never edit
  `config.toml` yourself.** In a terminal, `trackchat writes on` does the
  same.
- Rekordbox running: planning works; close Rekordbox to apply.
- `desktop` warning in the doctor report: the entry points at an install
  that no longer exists. Running `trackchat desktop install` again fixes
  it.

If the tools are still missing after a restart, ask them to run
`trackchat doctor` and paste its `desktop` line, and to look at the
desktop app's log: `~/Library/Logs/Claude/mcp-server-trackchat.log` on
macOS, `%APPDATA%\Claude\logs\mcp-server-trackchat.log` on Windows.

## 4. Finish

Suggest what to try, for example "find unplayed tracks over 125 BPM" or
"what's wrong with my library?". To update later they run
`uv tool upgrade trackchat` and restart the desktop app.
