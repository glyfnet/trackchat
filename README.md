# claude-rekordbox

A Claude Code plugin, named `rekordbox`, for DJ library prep. It lets Claude
read and edit your local Rekordbox 6/7 library: search tracks in plain
language, fix tags, build and organise playlists, prep sets, and find
missing files, duplicates and untagged tracks. Every change is previewed
first and backed up before it is written.

## Install

1. Install [uv](https://docs.astral.sh/uv/) (`brew install uv` on macOS, or
   the Windows installer). It's the only prerequisite: uv fetches Python 3.13
   and every Python dependency itself.
2. Optional: install [FFmpeg](https://ffmpeg.org/) if you want to convert
   audio formats, or relink tracks to re-encoded files.
3. In Claude Code:

   ```text
   /plugin install rekordbox --marketplace glyfnet/claude-rekordbox
   ```

   On older Claude Code versions, add the marketplace first:
   `/plugin marketplace add glyfnet/claude-rekordbox`, then
   `/plugin install rekordbox@claude-rekordbox`.

The first start takes several seconds while uv downloads the dependencies
into Claude Code's plugin data folder. Later starts take under a second.

### Turning on writes

Reading works straight away. Writing is off until you turn it on: ask
Claude for the library status, which shows the config file's path, and set
`writes_enabled = true` in that file yourself. Claude won't edit it for you.

## What you can ask

| Skill | For example |
| --- | --- |
| `/rekordbox:find` | "unplayed deep house between 120 and 124 BPM in 8A or 9A" |
| `/rekordbox:edit` | "strip (Original Mix) from my titles", "tag these Warmup" |
| `/rekordbox:playlist` | "make a smart playlist of everything added this month" |
| `/rekordbox:prep-set` | "a 90 minute warm-up from 118 to 124 BPM, saved in Gigs" |
| `/rekordbox:clean-tags` | "tidy the tags in my Techno playlist" |
| `/rekordbox:health-check` | "what's wrong with my library?" |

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
