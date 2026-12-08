# TrackChat

A Claude Code plugin, named `trackchat`, for DJ library prep. It lets Claude
read and edit your local Rekordbox 6/7 library: search tracks in plain
language, fix tags, build and organise playlists, prep sets, and find
missing files, duplicates and untagged tracks. Every change is previewed
first and backed up before it is written.

## Install

### Before you install

| | macOS | Windows |
| --- | --- | --- |
| **[uv](https://docs.astral.sh/uv/)** (required) | `brew install uv`, or `curl -LsSf https://astral.sh/uv/install.sh \| sh` | `winget install --id=astral-sh.uv -e` |
| **Rekordbox 6 or 7** (required) | open it once so it creates its library | same |
| **[FFmpeg](https://ffmpeg.org/)** (optional) | `brew install ffmpeg` | `winget install --id=Gyan.FFmpeg -e` |

uv is the only tool the plugin needs: it fetches Python 3.13 and every
Python dependency itself. FFmpeg is needed only to convert audio formats or
relink tracks to re-encoded files. Restart Claude Code after installing uv
so it is on your PATH.

### Install the plugin

1. In Claude Code:

   ```text
   /plugin install trackchat --marketplace glyfnet/trackchat
   ```

   On older Claude Code versions, add the marketplace first:
   `/plugin marketplace add glyfnet/trackchat`, then
   `/plugin install trackchat@trackchat`.

2. Run `/trackchat:setup`. It checks that uv is installed, downloads the
   Python dependencies into Claude Code's plugin data folder (this takes up
   to a minute the first time, then starts take under a second), finds your
   Rekordbox library and prints a report like this:

   ```text
   [OK  ] python    Python 3.13.1, plugin 0.1.0
   [OK  ] library   /Users/you/Library/Pioneer/rekordbox/master.db: 2140 tracks, 87 playlists
   [INFO] config    Writes are off. To allow changes, set writes_enabled = true in ...
   [WARN] ffmpeg    ffmpeg and ffprobe not on PATH. Optional: ...
   ```

   If it shows a `FAIL` line, it explains how to fix it. If the plugin's
   tools were missing before, run `/reload-plugins` afterwards.

If uv is missing, the plugin says so when a session starts.

### Turning on writes

Reading works straight away. Writing is off until you turn it on: ask
Claude for the library status, which shows the config file's path, and set
`writes_enabled = true` in that file yourself. Claude won't edit it for you.

## What you can ask

| Skill | For example |
| --- | --- |
| `/trackchat:find` | "unplayed deep house between 120 and 124 BPM in 8A or 9A" |
| `/trackchat:edit` | "strip (Original Mix) from my titles", "tag these Warmup" |
| `/trackchat:playlist` | "make a smart playlist of everything added this month", "export my Friday set as a printable setlist" |
| `/trackchat:prep-set` | "a 90 minute warm-up from 118 to 124 BPM, saved in Gigs" |
| `/trackchat:clean-tags` | "tidy the tags in my Techno playlist" |
| `/trackchat:gig-ready` | "is my Friday set ready to export?", "will it play on old CDJs?" |
| `/trackchat:tracklist` | "which of these tracks do I own?" (paste a tracklist) |
| `/trackchat:health-check` | "what's wrong with my library?", "which MP3s should I upgrade?" |
| `/trackchat:setup` | "set up the trackchat plugin", "why aren't the rekordbox tools working?" |

You don't need the slash commands: Claude picks the right skill from what
you ask. The full list of tools is in
[docs/tool-reference.md](docs/tool-reference.md).

## Safety

- **Preview first.** Every change is a plan you see before anything is
  written, and large changes need you to confirm the number of tracks.
- **Backups.** Before each write the plugin copies `master.db` (and, for
  removals, relinks and conversions, the affected analysis and artwork
  files) into its own backup folder. Ask Claude to list backups or undo a
  change; restoring brings the whole library back to that point.
- **Rekordbox must be closed** to apply a change. You can still search and
  plan while it is open.
- **Audio files are never deleted** unless you ask for it and then confirm
  it separately. Backups don't hold audio files.
- A guard hook stops Claude from editing the library files or the plugin's
  config directly.

Keep your own backups too (Rekordbox: *File > Library > Backup Library*).

## Privacy and data

- **Runs on your computer.** The plugin's server runs locally and reads
  your Rekordbox database directly. The plugin itself makes no network
  calls and sends no telemetry.
- **What Claude sees.** Track details that tools return (titles, artists,
  playlists, file paths) appear in your Claude conversation, like anything
  else you share with Claude.
- **One download.** On first start, and after an update, uv downloads
  Python and the plugin's pinned Python packages (from PyPI and Astral's
  Python builds) into Claude Code's plugin data folder.
- **Writes are off by default.** Searching, checks and previews only read.
  Changes need `writes_enabled = true` in the plugin's `config.toml`,
  which you edit yourself, then a preview you approve.
- **What the plugin keeps.** Its config, database backups (the last 20 by
  default) and a change log (the undo history, which can contain track
  titles and the values that changed) stay in its data folder:
  `~/Library/Application Support/trackchat` on macOS,
  `%LOCALAPPDATA%\trackchat` on Windows. Uninstalling the plugin doesn't
  delete them; delete the folder yourself if you want them gone.
- **Hooks.** The plugin ships two hooks, and neither changes Claude Code's
  permission settings:
  - A **session-start check** that only looks for `uv` on your PATH and
    shows install instructions if it is missing.
  - A **guard** that runs before Claude's file-editing tools and shell
    commands. It blocks Claude from editing the plugin's data folder
    (config, backups, change log), Rekordbox's `master.db` files and
    `masterPlaylists6.xml`, and any command that mentions
    `writes_enabled`, so only you can turn writes on and every library
    change goes through a preview. It is a best-effort check, not a
    sandbox.

Not affiliated with Pioneer DJ or AlphaTheta. "Rekordbox" is a trademark of
AlphaTheta Corporation.

## Built on

- [rekordbox-edit](https://github.com/jviall/rekordbox-edit) (MIT): safe bulk
  edit, import, remove, relink and convert, with dry runs and checks
- [pyrekordbox](https://github.com/dylanljones/pyrekordbox) 0.4.4 (MIT): the
  Rekordbox 6/7 database layer that rekordbox-edit is built on. We use it
  directly for playlists, smart playlists, My Tags, colour and key.

## Development

```sh
make setup   # uv sync, then make fixture
make fixture # sample ~50 tracks from your local library into tests/fixtures/
make check   # lint, format check, mypy --strict, tests, tracked-database check,
             # and that docs/tool-reference.md is current
make docs    # regenerate docs/tool-reference.md after changing a tool
uv run trackchat doctor  # the setup check, against your config
```

`make fixture` copies your library to a temp folder and samples it there;
it never opens the live files and works while Rekordbox is running. Pass
`FIXTURE_ARGS="--source DIR --seed 2 -n 80"` to read another copy or change
the sample. The fixture stays on your machine and is git-ignored. Without
one, integration tests are skipped. To try a local checkout in Claude Code,
run `claude --plugin-dir <path to this repo>`.

Design documents: [project brief](docs/project-brief.md),
[requirements](docs/requirements.md),
[library survey](docs/library-survey.md) and
[specification](docs/specification.md). See [CLAUDE.md](CLAUDE.md) for the
project rules.
