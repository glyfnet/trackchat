# TrackChat

Lets Claude read and edit your local Rekordbox 6/7 library from the
**Claude desktop app**'s chat. Search tracks in plain language,
fix tags, build and organise playlists, prep sets, and find missing files,
duplicates and untagged tracks. Every change is previewed first and backed
up before it is written.

TrackChat is a local MCP server: a small program on your computer that the
desktop app starts and talks to. Your library never leaves your computer;
Claude sees only what the tools return in your chat.

## Install

### Before you install

| | macOS | Windows |
| --- | --- | --- |
| **[Claude desktop app](https://claude.ai/download)** | install it and sign in | same |
| **[uv](https://docs.astral.sh/uv/)** (required) | `brew install uv`, or `curl -LsSf https://astral.sh/uv/install.sh \| sh` | `winget install --id=astral-sh.uv -e` |
| **Rekordbox 6 or 7** (required) | open it once so it creates its library | same |
| **[FFmpeg](https://ffmpeg.org/)** (optional) | `brew install ffmpeg` | `winget install --id=Gyan.FFmpeg -e` |

uv installs Python 3.13 and every Python package TrackChat needs. FFmpeg
is needed only to convert audio formats or relink tracks to re-encoded
files. Open a new terminal window after installing uv so it is on your PATH.

### Set up the Claude desktop app

In a terminal (Terminal on macOS, PowerShell on Windows):

1. Install TrackChat:

   ```sh
   uv tool install git+https://github.com/glyfnet/trackchat
   ```

2. Check that it finds your library:

   ```sh
   trackchat doctor
   ```

   ```text
   [OK  ] python    Python 3.13.1, plugin 0.3.0
   [OK  ] library   /Users/you/Library/Pioneer/rekordbox/master.db: 2140 tracks, 87 playlists
   [INFO] config    Writes are off. To allow changes, ask Claude to turn on writes ...
   [WARN] ffmpeg    ffmpeg and ffprobe not on PATH. Optional: ...
   [INFO] desktop   Not connected to the Claude desktop app. Run: trackchat desktop install
   ```

   A `FAIL` line says what to fix. If Rekordbox keeps its library
   somewhere unusual, set `db_path` in the config file the report names.

3. Connect it to the desktop app:

   ```sh
   trackchat desktop install
   ```

   This adds a `trackchat` entry to the desktop app's list of local MCP
   servers (`claude_desktop_config.json`, the file behind *Settings >
   Developer > Edit Config*) and keeps everything else in that file. The
   previous file is saved in TrackChat's data folder first.

4. **Quit the desktop app completely** (macOS: Claude > Quit; Windows:
   right-click the tray icon > Quit) and open it again. In a new chat, ask
   "what's my Rekordbox library status?"

To update later: `uv tool upgrade trackchat`, then restart the desktop app.
To disconnect: `trackchat desktop uninstall`.

If the tools don't appear, run `trackchat doctor` again: its `desktop` line
says whether the entry is there. The desktop app's log for the server is
`~/Library/Logs/Claude/mcp-server-trackchat.log` on macOS and
`%APPDATA%\Claude\logs\mcp-server-trackchat.log` on Windows.

### Add the skills

The TrackChat plugin adds skills that guide Claude through longer jobs:
set prep, tag clean-ups, gig checks and so on. In the desktop app, open
**Customize > Plugins**, choose **Add marketplace**, enter
`glyfnet/trackchat`, then install **TrackChat**. The tools work without
it; the skills make the bigger workflows more reliable.

### Turning on writes

Reading works straight away. Changes are off until you allow them: ask
Claude to "turn on writes". A **TrackChat dialog opens on your computer**
(outside the chat); click **Turn on writes** to allow changes. Claude
can't click it for you, and if you cancel or ignore it for 45 seconds,
nothing changes. Ask Claude to "turn off writes" at any time.

In a terminal, `trackchat writes on` and `trackchat writes off` do the
same.

## What you can ask

Ask in your own words; Claude picks the right tools and skill.

| Skill | For example |
| --- | --- |
| find | "unplayed deep house between 120 and 124 BPM in 8A or 9A" |
| edit | "strip (Original Mix) from my titles", "tag these Warmup" |
| playlist | "make a smart playlist of everything added this month", "export my Friday set as a printable setlist" |
| prep-set | "a 90 minute warm-up from 118 to 124 BPM, saved in Gigs" |
| clean-tags | "tidy the tags in my Techno playlist" |
| gig-ready | "is my Friday set ready to export?", "will it play on old CDJs?" |
| new-music | "import ~/Downloads/Album.zip into Apple Music and Rekordbox", "what's in Apple Music that isn't in Rekordbox?" |
| usb | "get my Friday set and all my unplayed techno onto my USB for CDJ-3000s", "will it fit on a 64 GB stick?", "what's out of date on my stick?" |
| shop | "which tracks should I re-buy in lossless?", "which artists should I check on Beatport for new music?", "I downloaded these, which are upgrades?" |
| configure | "configure TrackChat", "set up my cue settings", "show me the colour schemes", "make builds orange", "turn on the 8 bars left cue" |
| cues | "add colour-coded intro and outro hot cues from the phrases to my Friday set", "put hot cues on the drops and breakdowns", "which cue colour schemes are there?", "remove the phrase cues from this playlist", "what are the phrases in this track?" |
| tracklist | "which of these tracks do I own?" (paste a tracklist) |
| health-check | "what's wrong with my library?", "find duplicate tracks and merge them", "clean up duplicate cues", "which MP3s should I upgrade?" |
| setup | "set up TrackChat", "why aren't the TrackChat tools working?" |

The full list of tools is in
[docs/tool-reference.md](docs/tool-reference.md).

## Safety

- **Preview first.** Every change is a plan you see before anything is
  written, and large changes need you to confirm the number of tracks.
- **Backups.** Before each write TrackChat copies `master.db` (and, for
  removals, relinks and conversions, the affected analysis and artwork
  files) into its own backup folder. Ask Claude to list backups or undo a
  change; restoring brings the whole library back to that point.
- **Rekordbox must be closed** to apply a change. You can still search and
  plan while it is open.
- **New files go into new folders.** Unzipping a download never
  overwrites anything, and adding to Apple Music only adds. Both need
  writes on, and Claude asks first.
- **Your USB sticks are only read.** TrackChat builds and checks the
  playlists for a stick and can compare a plugged-in stick with your
  library; Rekordbox writes the stick when you sync it.
- **Audio files are never deleted** unless you ask for it and then confirm
  it separately. Backups don't hold audio files.
- **Only you turn on writes.** Claude can ask, but only your click in the
  TrackChat dialog on your computer turns writes on. The dialog's text is
  fixed, so nothing Claude writes appears in it. If you've added a tool
  that edits files on your computer (such as a filesystem server), don't
  let it change TrackChat's `config.toml` or the Rekordbox database files.

Keep your own backups too (Rekordbox: *File > Library > Backup Library*).

## Privacy and data

- **Runs on your computer.** TrackChat's server runs locally and reads
  your Rekordbox database directly. It makes no network calls and sends no
  telemetry.
- **What Claude sees.** Track details that tools return (titles, artists,
  playlists, file paths) appear in your Claude conversation, like anything
  else you share with Claude.
- **One download.** When you install or update TrackChat, uv downloads
  Python and its pinned Python packages (from GitHub, PyPI and Astral's
  Python builds) into uv's tools folder. The plugin is only skills (text)
  and runs nothing.
- **The desktop app's config.** `trackchat desktop install` and
  `uninstall` change only the `trackchat` entry in
  `claude_desktop_config.json`. They first copy the file, as it was, into
  TrackChat's data folder (the last 10 copies are kept). The entry records
  the path to TrackChat's Python and your terminal's PATH, so the server
  can find FFmpeg.
- **Writes are off by default.** Searching, checks and previews only read.
  Changes need you to turn writes on (the dialog, or `trackchat writes on`,
  which sets `writes_enabled = true` in TrackChat's `config.toml`), then a
  preview you approve.
- **What TrackChat keeps.** Its config, database backups (the last 20 by
  default) and a change log (the undo history, which can contain track
  titles and the values that changed) stay in its data folder:
  `~/Library/Application Support/trackchat` on macOS,
  `%LOCALAPPDATA%\trackchat` on Windows. Uninstalling TrackChat doesn't
  delete them; delete the folder yourself if you want them gone.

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
uv run trackchat doctor           # the setup check, against your config
uv run trackchat desktop install  # point the desktop app at this checkout
```

`make fixture` copies your library to a temp folder and samples it there;
it never opens the live files and works while Rekordbox is running. Pass
`FIXTURE_ARGS="--source DIR --seed 2 -n 80"` to read another copy or change
the sample. The fixture stays on your machine and is git-ignored. Without
one, integration tests are skipped. After `uv run trackchat desktop
install`, the desktop app runs this checkout's code: restart the app to
pick up changes.

Design documents: [project brief](docs/project-brief.md),
[requirements](docs/requirements.md),
[library survey](docs/library-survey.md) and
[specification](docs/specification.md). See [CLAUDE.md](CLAUDE.md) for the
project rules.
