# CLAUDE.md

A local MCP server (`trackchat`) for the Claude desktop app's chat that
edits a local Rekordbox 6/7 library, plus a skills-only plugin (D-27).
`trackchat desktop install` connects the desktop app (D-26). The spec is
the source of truth: read [docs/specification.md](docs/specification.md)
before changing behaviour, and cite the FR/NFR/D IDs a change implements.

## Commands

- `make setup`: `uv sync`, then `make fixture` (samples the local library;
  `FIXTURE_ARGS="--source tests/fixtures/source"` reads the saved copy)
- `make check`: ruff, ruff format check, mypy strict, pytest with coverage,
  and the tracked-database check. Must pass before every commit.
- `make test-unit`: unit tests only (what CI runs)

## Rules that are easy to break

- **Only `src/trackchat/library/` imports `pyrekordbox` or
  `rekordbox_edit`.** Ruff rule TID251 enforces it.
- **Nothing prints to stdout** in the server; stdout is the MCP transport.
  Log to stderr (D-12).
- **Every expected failure is a `PluginError(ErrorCode, msg)`**; tools are
  wrapped in `tool_boundary`, which turns it into a coded `ToolError` (D-20).
- **`apply_plan` is the only tool that writes the library.** The only
  other non-read-only tools are `enable_writes` and `disable_writes`,
  which change just `writes_enabled` in config.toml; `enable_writes` acts
  only on the user's click in a native dialog (D-28); `extract_zip`
  and `add_to_apple_music`, which add files outside the library and need
  writes on (D-31); and `save_cue_settings`, which changes only the
  `[cues]` table in config.toml (D-41). Every other tool is annotated
  read-only.
- **mcp 2.x types use snake_case attributes** (`is_error`,
  `structured_content`, `read_only_hint`).
- Library facts come from [docs/library-survey.md](docs/library-survey.md).
  If you rely on a new upstream behaviour, verify it and add it there first.

## Real library data

- Never open, copy from, or write to the user's live library
  (`~/Library/Pioneer/rekordbox/`) except through the fixture procedure in
  spec §12.1.
- `tests/fixtures/` holds a sample of the maintainer's library (in
  `share/`, the sampled tracks' analysis files; in `source/`, a full
  encrypted copy). It is git-ignored and must never be committed, quoted in tests, or sent
  anywhere. Tests assert on structure and counts, not titles or paths
  (FR-72).
- `tests/fixtures/usb/` is a copy of the maintainer's USB stick's database
  files (`make fixture-usb`), under the same rules. Never open its SQLite
  files (`exportLibrary.db`, `exportSyncCore.db`), there or on a stick:
  that writes their WAL files. `export.pdb` is read as bytes.
- Never open `tests/fixtures/source/` in place: opening a copy with
  pyrekordbox merges and deletes its WAL files. Copy it to a temp dir first.
- Half the library's track rows are tombstones (`rb_local_deleted = 1`)
  that pyrekordbox and rekordbox-edit both return. Every read filters them
  (survey, "Soft-deleted rows").
