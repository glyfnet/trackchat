# claude-rekordbox

A Claude Code plugin for DJ library prep. It lets Claude read and edit your
local Rekordbox library: search tracks in plain language, fix track
metadata, build playlists, and handle other common prep tasks.

> **Status:** spec v0.2; scaffold (T1) in place. Read these first:
>
> 1. [docs/project-brief.md](docs/project-brief.md): why we're building it, who it's for, scope
> 2. [docs/requirements.md](docs/requirements.md): numbered requirements (FR / NFR)
> 3. [docs/library-survey.md](docs/library-survey.md): what the two underlying libraries can do (checked against their source)
>
> 4. [docs/specification.md](docs/specification.md): architecture, tools, safety model, build plan

## Built on

- [rekordbox-edit](https://github.com/jviall/rekordbox-edit) (MIT): safe bulk
  search, edit, import, remove and convert, with dry runs and checks
- [pyrekordbox](https://github.com/dylanljones/pyrekordbox) 0.4.4 (MIT): the
  Rekordbox 6/7 database layer that rekordbox-edit is built on. We use it
  directly for playlists, smart playlists, My Tags, colour and key.

## Install

> Early development: only `get_library_status` exists, and it returns a stub.

1. Install [uv](https://docs.astral.sh/uv/) (`brew install uv` on macOS, or
   the Windows installer). It's the only prerequisite: uv fetches Python 3.13
   and every Python dependency itself.
2. Install FFmpeg only if you want audio conversion.
3. Install the plugin in Claude Code. A marketplace install line is coming
   with the first release; until then, use `claude --plugin-dir <path to this repo>`.

The first start takes several seconds while uv downloads the dependencies
into Claude Code's plugin data folder. Later starts take under a second.

Writes are off by default. To turn them on, set `writes_enabled = true` in
the config file whose path `get_library_status` reports.

## Development

```sh
make setup   # uv sync, then make fixture
make fixture # sample ~50 tracks from your local library into tests/fixtures/
make check   # lint, format check, mypy --strict, tests, tracked-database check
```

`make fixture` copies your library to a temp folder and samples it there;
it never opens the live files and works while Rekordbox is running. Pass
`FIXTURE_ARGS="--source DIR --seed 2 -n 80"` to read another copy or change
the sample. The fixture stays on your machine and is git-ignored. Without
one, integration tests are skipped. See [CLAUDE.md](CLAUDE.md) for the project rules.

## Safety

This plugin changes your Rekordbox database. Back up your library first
(Rekordbox: *File > Library > Backup Library*). Writes are refused while
Rekordbox is running.

Not affiliated with Pioneer DJ or AlphaTheta. "Rekordbox" is a trademark of
AlphaTheta Corporation.
