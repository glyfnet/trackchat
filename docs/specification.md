# Specification: trackchat

Status: **draft v0.2** (2026-12-06). This is the source of truth for the
build. Every task names the FR, NFR or D IDs it implements from
[requirements.md](requirements.md). Library facts come from
[library-survey.md](library-survey.md). Anything not verified there is
marked **TODO** with a question number (Section 14).

**Changes in v0.2:** a review against the pyrekordbox 0.4.4 and
rekordbox-edit 0.13.3 source, RBE's `research/` notes, the Claude Code
plugin docs and the `mcp` 2.3.0 SDK. It settled Q-04, Q-08, Q-09, Q-12 and
Q-13. It added D-14 to D-22, PRB write rules (§6.4), WAL-safe backup and
restore, `share/` file backups, a guard hook, and contract tests for
upstream behaviour. It also corrected the plugin manifest (the venv must
not live in the plugin root).

---

## 1. Summary

trackchat has two parts:

1. A **local MCP server** in Python, run over stdio. It reads and writes
   the user's Rekordbox 6/7 library through **rekordbox-edit 0.13.3** and
   **pyrekordbox 0.4.4** (D-01).
2. **Skills** that teach Claude the DJ-prep workflows: find, edit,
   playlist, prep-set, clean-tags and health-check.

It runs only in the **Claude desktop app's chat** (D-27). The desktop
app starts the server from its own local MCP config (D-26, FR-85); the
skills come as a skills-only plugin added under Customize > Plugins.

Claude turns plain-language requests into typed tool calls. The server
enforces every rule: read-only by default, a preview before every write,
confirmation tokens, backups, and no writes while Rekordbox is running.
Nothing leaves the machine except what Claude shows in the conversation
(NFR-01).

## 2. Decision log

D-01 to D-04 are in the requirements. Decisions this spec adds:

| ID | Decision | Why |
| --- | --- | --- |
| D-05 | **The repository root is the plugin root.** `.claude-plugin/plugin.json`, `skills/` and the Python package all live in one tree, and the server starts with `uv run --project ${CLAUDE_PLUGIN_ROOT}`. | The installed plugin then contains the server code. Only one thing to version. |
| D-06 | **Search runs on an in-memory track index**, not on rekordbox-edit's `search`. The index is built with one joined pyrekordbox query and filtered by pure Python functions. | RBE filters lack BPM, key, rating, colour, My Tag, date and play count (FR-10). 20k rows fit easily in memory (NFR-03), and pure filters are unit-testable without a database. |
| D-07 | **Writes target tracks by ID.** Plans pass `track_ids` to rekordbox-edit, never free-text filters. | What the user previewed is exactly what gets written (FR-50, FR-51). |
| D-08 | **Plan, then apply.** Every write is two calls: `plan_*` returns a preview and a token, and `apply_plan(token)` executes it. Plans may be made in read-only mode, but cannot be applied. | Claude can't apply a change it hasn't shown. FR-03 is enforced at apply time. |
| D-09 | **rekordbox-edit plans are replayed with its own `ops` argument.** We call `edit(db, req, dry_run=True)` to plan and `edit(db, req, ops=planned_ops)` to apply. The same applies to `import_tracks` and `remove`. | RBE then re-checks each op itself and reports `db_or_fs_changed` for a row that is gone or a file check that now fails. *Contract test (T7):* it does **not** compare field values, so a value changed after planning would be overwritten; the plugin's fingerprint check (`PLAN_STALE`, §10.2 step 4) is the guard against that. |
| D-10 | **A backup is the full library state that the plugin writes to:** `master.db`, `master.db-wal`, `master.db-shm` and `masterPlaylists6.xml`. | pyrekordbox updates `masterPlaylists6.xml` on playlist changes (`database.py`, `commit()`), so restoring the DB alone would leave the two out of sync. |
| D-11 | **Per-user state goes in platformdirs folders** (`user_data_dir("trackchat")`). Config is TOML, read with stdlib `tomllib`. | platformdirs is already a rekordbox-edit dependency, so there's no new package. |
| D-12 | **Stdout is reserved for MCP.** All logging goes to stderr and an optional debug log file. | The stdio transport breaks if anything else is printed. |
| D-13 | **Tooling:** uv, ruff, mypy (strict), pytest + pytest-cov, and `make`. | Same family as rekordbox-edit. A small, standard set. |
| D-14 | *Superseded by D-27.* **The venv lives in `${CLAUDE_PLUGIN_DATA}`, not the plugin root.** The manifest sets `UV_PROJECT_ENVIRONMENT=${CLAUDE_PLUGIN_DATA}/venv`, and `uv run --frozen` syncs it from `uv.lock` on start. | Claude Code copies each plugin version to its own cache folder and removes old ones 14 days after an update, and its docs say "don't write state" in `${CLAUDE_PLUGIN_ROOT}`. `${CLAUDE_PLUGIN_DATA}` persists across updates, and `${...}` is expanded in an MCP server's `command`, `args` and `env`. |
| D-15 | **The plugin's `name` must not start with `claude-`.** Claude Code rejects names starting with `claude-`, `anthropic-` or `cc-plugin-`. The repo can stay `trackchat`, but `plugin.json` uses `rekordbox` (D-23). | Validation error at install. |
| D-16 | **PRB plans commit exactly once.** `writes_prb.py` never calls a pyrekordbox function that commits internally (`remove_from_playlist`, `update_content_path`, `update_content_filename` with `commit=True`). Playlist removal is done in the adapter: delete the `DjmdSongPlaylist` rows, then renumber `TrackNo`, all before one `db.commit()`. A contract test patches `commit` and fails if it is called more than once per plan. | Otherwise a failure halfway through a plan leaves a partly applied change in the DB, and the "rollback on error" promise in §10.2 does not hold. |
| D-17 | **Isolate pyrekordbox's process-global change tracker.** The read handle never assigns to ORM attributes. Before a write handle executes, the adapter calls `RekordboxAgentRegistry.clear_buffer()`. After every apply it also clears `__update_history__`. | The tracker's buffer is a class attribute shared by every handle in the process (survey). Stale entries from earlier work would otherwise be stamped by the next `commit()`, and the history list grows without limit in a long-running server. |
| D-18 | **Every apply also takes rekordbox-edit's lock**, `rekordbox_edit.locking.database_lock(db_dir, "trackchat", 5 s)`, around the backup and the write. *Revised in T7:* the lock is a filelock singleton and re-entrant within one process (its docstring says so), so RBE's own `writing()` can take it again inside without deadlock. | This shuts out a concurrent `rbe` CLI run during both the backup and the write. |
| D-19 | **Backups include affected `share/` files.** For `remove`, `relink` and `convert` plans, the backup also copies each affected track's ANLZ directory (`get_anlz_dir`) and artwork files (`ImagePath`) under `<backup>/share/…`, keeping their relative paths. | RBE `remove` deletes those files, and `relink`/`convert` rewrite the path tag inside ANLZ files. Restoring only `master.db` would bring back rows whose analysis files are gone. |
| D-20 | **MCP SDK: `mcp==2.3.0`, `MCPServer` API.** Each tool returns a Pydantic model (structured output). Each anticipated error is raised as `ToolError` whose message starts with the stable code (`"PLAN_STALE: …"`). Each tool declares `ToolAnnotations`: `readOnlyHint=True` for R and P tools, and `destructiveHint=True` only on `apply_plan`. | Any exception other than `ToolError` reaches the model only as "Error executing tool", which would hide the error codes the skills depend on. The annotations let Claude Code's permission UI tell reads apart from the one writing tool. |
| D-21 | *Superseded by D-27.* **Ship a guard hook.** The plugin's `hooks/hooks.json` adds a `PreToolUse` hook on `Edit\|Write\|MultiEdit\|NotebookEdit\|Bash` that blocks changes to the plugin's data folder (config, backups, change log) and to `master.db*`/`masterPlaylists6.xml` in the Rekordbox folder (default locations plus `db_path`). It runs with `uv run --no-project python`, since `python3` is not reliably on PATH on Windows and uv is already required. | `writes_enabled` lives in a file that Claude's own file tools could otherwise change. The hook makes "only the user enables writes" (FR-03) hold in practice. It is a best-effort guard; Bash matching can't be complete. |
| D-22 | **Treat `rekordboxAgent` as a warning, not a blocker.** `get_library_status` reports whether `rekordboxAgent` is running. `apply_plan` adds a warning to the plan but doesn't refuse. | pyrekordbox's process check doesn't match it (exact name match). Whether the agent writes to `master.db` while Rekordbox is closed is unknown (Q-14). |
| D-24 | *Superseded by D-27.* **Setup is a skill plus a check command, not an install hook** (T20). Plugins have no install step, and the `Setup` hook event only fires with `--init`. So: (a) the server's own `uv run --frozen --no-dev` command installs the dependencies on first start, without dev tools; (b) `/trackchat:setup` lists what the user installs themselves (uv, Rekordbox, optional FFmpeg) and runs that same command with `trackchat doctor`, which reads the config, opens the library read-only and prints OK/WARN/FAIL lines; (c) a `SessionStart` hook (`hooks/check_uv.sh`, plain sh with no uv or Python) shows a `systemMessage` with install commands when uv is missing. The doctor never writes, and the skill never turns writes on (FR-03). | Without uv the MCP server just fails to start, with an error that doesn't say what to install. A unit test keeps the skill's command equal to the manifest's. |
| D-23 | *Superseded by D-25.* **The plugin is named `rekordbox`** (settles Q-11, maintainer's decision 2026-12-07). Commands read `/trackchat:find` and so on. The Python package and the repo stay `trackchat` / `trackchat`. | The clearest name for users. "Rekordbox" is an AlphaTheta trademark, and the maintainer accepted that risk. The README and `plugin.json` description say the plugin is unaffiliated, and nothing uses AlphaTheta logos or branding. Revisit if AlphaTheta objects or a marketplace rejects the name. |
| D-25 | **Everything is named `trackchat`** (maintainer's decision 2026-12-08, T21; supersedes D-23). The plugin, marketplace, MCP server, repo (`glyfnet/trackchat`), Python package (`trackchat`), command (`trackchat`, `trackchat doctor`), data folder (`<user data dir>/trackchat`) and env vars (`TRACKCHAT_*`) all use it. Commands read `/trackchat:find` and so on. "Rekordbox" appears only to say which app it works with, with "not affiliated" wording. No migration of the old data folder: the plugin had no users before the rename. | "rekordbox" is AlphaTheta's trademark, and Anthropic's directory rejects names that look like they come from a company they don't. |
| D-26 | **The Claude desktop app is the standard client, through its own local MCP config** (maintainer's decision 2026-12-09, T28). `uv tool install git+https://github.com/glyfnet/trackchat` installs the package; `trackchat desktop install` adds `mcpServers.trackchat` to the desktop app's `claude_desktop_config.json`, running `<sys.executable> -m trackchat` with the shell's PATH (§4, "Desktop app entry"). It keeps every other key, copies the old file to `<data_dir>/desktop-config-backups/` (last 10), writes atomically, and refuses a temporary `uvx` environment. `trackchat doctor` adds a `desktop` line. The plugin stays for Claude Code and the directory listing (*superseded by D-27: the plugin is skills only*). | The desktop app's chat ignores a plugin's local MCP server (Anthropic's plugin platform-support table, checked 2026-12-09), and the directory no longer accepts desktop extensions (MCPB). A localhost URL can't work as a connector: connectors must be `https://` and are reached from Anthropic's cloud. The desktop app's own config does start local servers on the user's computer. Trade-offs: `uv tool install` resolves from `pyproject.toml`, not `uv.lock`, so rekordbox-edit, pyrekordbox and mcp stay exactly pinned (NFR-05) but transitive packages may float; chat gets the tools without the skills; the guard hook (D-21) doesn't run there, though chat has no file-editing tools unless the user adds some. |
| D-27 | **Desktop chat only; the plugin is skills only** (maintainer's decision 2026-12-09, T29; supersedes D-14, D-21 and D-24, and the plugin half of D-26). The plugin drops `mcpServers` and both hooks (`hooks.json`, `guard.py`, `check_uv.sh`); it carries the nine skills, installed in the desktop app under Customize > Plugins. The server comes only from `trackchat desktop install` (D-26). `/trackchat:setup` gives the user the terminal commands and checks the result with `get_library_status`, because chat can't run commands on the user's computer. FR-57 is withdrawn. | The maintainer wants TrackChat used only from the desktop app's chat. There, a plugin's local server and hooks are ignored, so keeping them only served Claude Code. The guard hook's job (FR-03 holding in practice) is moot in chat, which has no file-editing tools unless the user adds some; the README says not to let such a tool change the config. `apply_plan` still refuses while `writes_enabled` is false. Claude Code support is in git history before T29. |
| D-28 | **The user turns writes on from chat by confirming in a dialog outside it** (maintainer's decision 2026-12-09, T31; replaces §5's "no MCP tool can change it"). `enable_writes` takes no input. It opens a native dialog on the user's computer with fixed text: macOS `osascript` `display dialog`, with Cancel as the default button and giving up after 45 s; Windows `WScript.Shell.Popup` (Yes/No, No default, on top, 45 s). Only **Turn on writes** / Yes sets `writes_enabled = true`. Cancel, a timeout or no dialog (other platforms) leave it off, and the result tells Claude not to ask again unless the user does. `disable_writes` needs no confirmation. `trackchat writes on\|off` does the same from a terminal. | Editing `config.toml` by hand was the main setup hurdle for desktop chat users. The rule existed so that text Claude reads (track comments, pasted tracklists, web pages) can't turn writes on. A dialog the server opens itself keeps that: Claude can neither answer it nor put words in it. MCP elicitation forms were rejected: the SDK warns that the client, which may be an agent, decides how to answer them, so they don't prove a person agreed. A plain tool would rely on the desktop app's per-tool approval, which users can set to always allow. Previews, `apply_plan`'s checks and backups are unchanged. |
| D-29 | **TrackChat never writes to a USB stick; Rekordbox does** (maintainer's decision 2026-12-09, T32, option A of three). `check_usb_ready` checks a folder of playlists for a stick (§9.11) and the `usb` skill builds that folder with ordinary playlist plans, then tells the user to sync the stick from Rekordbox. The plugin now carries ten skills. | A stick needs two reverse-engineered databases (`export.pdb` and the encrypted OneLibrary `exportLibrary.db`) plus per-track analysis files, and the CDJ-3000X reads only OneLibrary. No open-source writer has a player test of a new OneLibrary, a bad stick shows up at the gig, and Rekordbox 7.3 already keeps both libraries in step (survey, "USB sticks and Rekordbox sync"). Rejected: writing the stick. Reading the stick was first rejected, then chosen in D-30. |
| D-30 | **Read the stick's `export.pdb` to compare it with the library** (maintainer's decision 2026-12-10, T33, option B). `device/pdb.py` is TrackChat's own read-only DeviceSQL reader, decoding only tracks, their lookup tables, playlists and entries (§6.5); `compare_usb` reports what a Rekordbox sync would change (§9.12). OneLibrary is not read: it is encrypted with a key whose derivation is disputed, and Rekordbox keeps both libraries in step. Nothing on a stick is opened for writing, and its SQLite files are never opened at all. | There was no maintained Python reader to pin: `rekordbox-pdb` isn't on PyPI, and pyrekordbox 0.4.4 has none. The format is well documented by the community and the reader is small, pure and checked against the maintainer's stick (survey). It adds no dependency. |
| D-31 | **Downloads go zip → Apple Music → Rekordbox, as separate steps, tagged with the importer's stage name** (maintainer's decision 2026-12-10, T34). `inspect_zip` (read) then `extract_zip` put a downloaded zip's audio in a new folder; `add_to_apple_music` adds files to Music and returns where Music keeps them; `compare_apple_music` lists Music songs Rekordbox lacks; `plan_import` gains `my_tags` and `create_missing_in`, so one plan imports and tags. The stage name is a My Tag in an **Imported by** section (the maintainer chose My Tag over Comment). `extract_zip` and `add_to_apple_music` are not plans: they never touch the Rekordbox library, so they skip `apply_plan`'s backup and Rekordbox-closed check, but they need writes on like every change, and the skill asks first. Apple Music is reached with JXA through `osascript`; TrackChat downloads nothing (NFR-01). The plugin now carries eleven skills. | Users buy music as zips and keep Apple Music as their main library; Rekordbox shares its files (survey, "Apple Music": 2,627 of 2,669 Music audio tracks are the same files). Importing Music's copy keeps one file per song. Apple's iTunesLibrary framework needs a signed app, so JXA is the only dependency-free way to read Music. Single steps let the user stop after any of them. |
| D-32 | **Duplicate cues are removed from both cue stores; duplicate tracks are merged, not just removed** (maintainer's decisions 2026-12-10, T35). `plan_remove_duplicate_cues` deletes `djmdCue` rows and rewrites the track's `contentCue` JSON and `rb_cue_count` in the same transaction (§9.15). Only same-type cues count by default: a memory cue on a hot cue is often deliberate (the maintainer's choice). `plan_merge_duplicates` moves playlists, My Tags, history, play counts and rating to the kept copy and commits, then RBE removes the copies (§9.16). `check_library` gains `duplicate_cues` and `same_audio` groups. | Rekordbox keeps every cue twice; changing one store would leave them disagreeing (survey, "Cues"). Removing a copy alone loses its playlist places, tags and history, so the old advice was "keep the copy that has them"; a merge keeps them whichever copy is better. The merge's two commits mean a failure in the RBE removal leaves the merge applied and the copies present; the backup taken first restores both. |
| D-33 | **Slow tools report their steps twice: live as MCP progress notifications, and in the result's `steps` list** (maintainer's decision 2026-12-09, T36). Library code calls `progress.step("…")`; the recorder is a ContextVar that `tool_boundary` sets per call and `Runtime.run` carries into the library thread, so no function gains an argument. `tool_boundary` adds a hidden `mcp_context` keyword (a `Context`, left out of the input schema by the SDK) to reach the request. Notifications are sent only when the client gave a `progressToken`, and a failed send is ignored. The skills tell Claude to say what is about to happen before a slow tool and to relay `steps` afterwards. | The chat shows nothing while a tool runs, and a backup of a large library or the first Apple Music read can take a minute. Log notifications aren't shown in the chat, and whether the desktop app shows progress notifications is unconfirmed, so the `steps` list is what reliably reaches the user. |
| D-34 | **Shopping lists and downloads, never the store itself** (maintainer's decision 2026-12-09, T37). TrackChat tells the user what to look for in any store or record pool (`find_upgrades`, `rank_artists`), and sorts out what they downloaded (`match_downloads`), then swaps better files in with a plan (`plan_upgrade_files`) or imports new ones (`plan_import`). It never searches, browses or downloads from a store. A swap is a rekordbox-edit `FolderPath` edit, one per track, so the track's row and everything attached to it stay. The plugin now carries twelve skills. | The maintainer asked for ZipDJ search and download. ZipDJ's terms (5.2) forbid "any automated system for the selection or downloading of files" on pain of losing the account, it offers no API, and its site refuses automated requests; Beatport and other pools have similar terms. The shopping list and the download matching are the useful parts and work for every store. Relinking keeps cues and history, which re-importing would lose. |
| D-35 | **Memory cues from Rekordbox's phrase analysis, written like Rekordbox writes them** (maintainer's decisions 2026-12-10, T38). TrackChat reads each track's beat grid (`PQTZ`) and phrases (`PSSI`) with its own reader (§6.6), places memory cues by fixed rules (§9.18) and adds `djmdCue` rows plus `contentCue` JSON entries in the shape of a memory cue the maintainer set in Rekordbox (survey, "Cues"). Memory cues, not hot cues (the maintainer's choice): pads stay free. Outro cues at the Outro phrase and 32 and 16 bars before the end (the maintainer's choice). The fixture now copies the sampled tracks' `.DAT` and `.EXT` files (the maintainer agreed). The plugin now carries thirteen skills. | Rekordbox 7's own CUE Analysis (auto) does something similar, but the maintainer wanted visible rules, a preview and no overwriting. pyrekordbox 0.4.4 refuses whole Rekordbox 7 `.EXT` files (an unknown tag), so only the two tags are decoded. The analysis files' cue tags (`PCOB`, `PCO2`) are not written; Rekordbox reads cues from the database and rewrites those tags on export. |
| D-36 | **Phrase cues as hot cues too, colour-coded, with replacement only per named track** (maintainer's decisions 2026-12-10, T39). `plan_phrase_cues` takes `cue_type` memory, hot or both. Hot cues go on pads in time order from A; a point with a hot cue within two beats keeps it (usually A on the intro). A pad holding another cue makes the track skip as `hot_cue_pads_taken` and is listed; the user decides track by track (the maintainer chose per track over one yes for all), and a second plan with `replace_hot_cues_on` removes and replaces those cues. Colours, the same on both cue types (the maintainer's choice): Intro green, Intro end aqua, 32 bars left orange, 16 bars left red, Outro purple; uncoloured cues with these names are coloured too. `plan_remove_cues` deletes cues by type, pad and comment on named tracks. | Hot cues are what DJs press; memory cues mark the waveform. Never overwriting a pad silently protects the maintainer's own cues. One colour per meaning makes the points recognisable on both. Colour numbers are community-reported (survey, "Cue colours"); the maintainer chose to use them over sampling. |
| D-37 | **A choice of colour schemes, and cues at drops, breakdowns and choruses** (maintainer's request 2026-12-10, T40). There is no industry standard for cue colours, so TrackChat ships named schemes from published conventions: `mix_zones` (D-36's colours, the default), `energy` (Digital DJ Pool: red drop, purple breakdown), `sections` (Cursa: blue intro, red drop, green outro) and `club` (an Engine DJ community thread: yellow intro, red drop, green breakdown). `list_cue_colour_schemes` returns each as a Markdown table for the user to pick; tools take `colour_scheme`, and config `cue_colour_scheme` sets the default without a tool that writes config. `recolour=true` moves cues TrackChat named to the chosen scheme. Section points come from phrase names: a Chorus phrase of a high-mood track is a **Drop**, of a mid or low-mood track a **Chorus**; Down is a **Breakdown**, Up a **Build**; one point per run, numbered from the second. The maintainer's "downbeat sections" are read as Rekordbox's Down phrases; every phrase starts on a downbeat, so each cue sits on bar 1. Drops, breakdowns and choruses are on by default (`sections`), builds on request. Eight pads pick points by usefulness (Intro, first drop or chorus, Outro, first breakdown, Intro end, later sections, builds, the countdown), then go in time order. | Colour meanings differ between DJs, so the user chooses, but one scheme per library keeps a colour meaning one thing. Phrase names are Rekordbox's own analysis, so no new audio analysis is needed. Points that don't fit on pads stay available as memory cues. |
| D-38 | **Every write needs the user's click in a window outside the chat** (maintainer's decision 2026-12-10, T41, after a cue removal of 614 cues on 47 tracks was applied without its widened scope being shown). After `apply_plan`'s checks and before the backup, it shows the stored plan in a native dialog (`dialogs.confirm`, the same as D-28: macOS `display dialog`, Windows `WScript.Shell.Popup`, Cancel default, 45 s): the summary, the counts of items added, changed and **REMOVED** (`approval.count_items`, from the changes: `removed`/`deleted` after values count each before entry, `- ` and `kept:` lines count as removals, `+ ` lines as adds), a note when removals or file deletes are included, the first 8 changes with removals first, and "...and N more". Only **Apply** writes. Cancel, a timeout or no dialog return `CONFIRMATION_REQUIRED` with nothing written; the plan stays, so the user can approve it on a second call. Library values in the text are passed as escaped string literals (AppleScript, PowerShell single quotes). | The chat preview depends on Claude following the skill; the window doesn't. The FR-55 track count missed a big cue removal on few tracks; counting items, and showing removals first, covers that. The text comes from the stored plan, not from Claude, so it shows what will be written. MCP elicitation isn't used, for D-28's reason. |
| D-39 | **Hot cues only where you jump to, on a fixed bank** (maintainer's decisions 2026-12-10, T42; replaces D-36's time order and D-37's pad tiers). Memory cues take every point; hot cues take only Intro, Drop, Chorus, Breakdown, Build and Outro, never Intro end or the countdown. One point per run of the same phrase. Pads: A Intro, B first drop or chorus, C first breakdown (two or more), D second drop or chorus, E the one before the last (four or more), F the last (three or more), G last breakdown, H Outro; empty C to F take leftover drops and choruses, then breakdowns, then builds, in time order (the maintainer chose C for the first breakdown). Builds are now in the default `sections`. `redo_hot_cues` (the maintainer's choice of an opt-in) removes hot cues named with a TrackChat point name that aren't on their layout pad and lays the track out again; other hot cues are never touched. | Pads are scarce and DJs press them to jump; countdown spots are for seeing on the waveform. A fixed bank means the same pad does the same thing on every track. Points crowded out by a mix point no longer lose their pad: hot points are planned without the Intro end and countdown. |
| D-40 | **One spot, one name** (maintainer's bug report 2026-12-10, T43). A section that starts within 2 beats of the Intro end or an N bars left point no longer gives that spot a memory cue named for the mix point and a hot cue named for the section: both are named `<section> / <mix point>` ("Drop / Intro end", "Breakdown 2 / 32 bars left"), at the section's beat. On the fixture, about 190 tracks go straight from the intro into an Up or Chorus phrase, and about 86 have a breakdown or drop starting exactly on a countdown point. A shared name's role is its section (it can go on a pad); its colour is the section's on a hot cue and the mix point's on a memory cue. `plan_remove_cues` comments match either part. | The labels were right (the section does start there, by Rekordbox's phrase analysis), but two names on one spot looked like a mislabel. Section first, so a CDJ's short pad label shows the section. Cues already written keep their names; re-plan to get the shared names. |
| D-41 | **Hot cue patterns, phrase names first, memory cues at every phrase change, settings saved for every chat** (maintainer's decisions 2026-12-14, T44; replaces D-39's single layout and D-40's shared names). Hot cues follow a named pattern (`core/hot_cue_patterns.py`): `trackchat_bank` (D-39, the default), `four_jobs` (Digital DJ Tips: start, breakdown, the drop after it, mix-out on A, B, C, H), `six_sections` (VirtualDJ: intro, groove, first drop, breakdown, final drop, outro), `mix_template` (Digital DJ Pool: first downbeat, mix-in, hook, main drop, breakdown, mix-out; G and H open) and `time_order` (D-36). A point is used once; a pad whose point is already used stays empty so the others keep their places. A guide's vocal or hook is read as the first Verse, else the first Build (Rekordbox has no vocal detection). Every cue is named for the phrase starting on its beat (the maintainer's rule): the Intro end is always a phrase start, so it is named for that phrase; an N bars left point within 2 beats of a phrase start takes its name and beat; the bar points are kept in `NewCue.also` and shown as `[also ...]`. Memory cues default to `every_phrase` (the maintainer's choice): a cue at each run start of every phrase, Verse and Bridge included (`Verse 1` and `Verse 2` are different runs, named Verse and Verse 2). Settings live in config.toml `[cues]` (`CueSettings`); `save_cue_settings` (the maintainer's choice of saving from chat) rewrites only that table and undoes any result that changes another setting or doesn't parse; names are checked on use, so a typo there never turns writes off. Call arguments override the saved settings. | Guides agree on the same pads for the same jobs on every track, not on the jobs, so the user chooses. A cue named for the phrase that starts there reads the same on the waveform and the pads. Older CDJs reportedly show only 10 memory cues per track from USB, which every_phrase can exceed; `memory_cues = "sections"` keeps fewer. |
| D-42 | **Lead-in memory cues before hot cues** (maintainer's request 2026-12-14, T44). Whenever memory cues are planned, the chosen pattern's hot cue points (whether or not hot cues are being added) each get memory cues `lead_in_bars` before them (`[cues] lead_in_bars`, default [32, 16], [] for none), named "32 bars before Drop 2" and coloured like the countdown (the smallest count `countdown[0]`). A lead-in before the first beat, or within 2 beats of any existing hot or memory cue, a memory cue being added or a lead-in kept before it, is left out. One on a phrase start is named for the phrase (D-41) with the bar name in `also`. | A DJ mixing in wants to see the phrase before a drop coming, wherever the pads are. Skipping marked spots keeps one cue per spot. |
| D-43 | **Groove bank pattern, lead-ins before every phrase, no memory cue on a hot cue** (maintainer's requests 2026-12-14, T45). A pattern `groove_bank`: A Intro, B groove (first Verse, else the Intro end), C first Drop or Chorus, D first Breakdown, G last Drop or Chorus (two or more), H Outro; empty pads from C to F take the other Drops and Choruses in song order. The groove of every pattern is never a Drop or Chorus point: when the intro runs straight into the drop there is no groove, and B stays empty. `[cues] lead_in_to` (`hot_cues`, the default and D-42, or `every_phrase`) sets what lead-ins go before; `every_phrase` targets every phrase start, never a bar-count point. `[cues] memory_at_hot_cues` (default true, D-32) set false leaves out every memory cue, lead-ins included, within 2 beats of a hot cue the track has or one being added (a hot cue `redo_hot_cues` removes no longer counts). Hot cues are now planned before memory cues so both see them. | The maintainer's own pad layout. On phrase-aligned tracks most lead-ins before every phrase land on phrase starts already marked, so the setting mostly adds lead-ins where phrases are off the 16-bar grid. A hot cue already shows on the waveform and the pads, so a memory cue on top is a duplicate; D-32's default stays for users who mix memory cues only. |
| D-44 | **Memory cues match the hot cue on their spot; `mix_zones` drops red** (maintainer's requests 2026-12-14, T45). The colour numbers were checked by the maintainer in Rekordbox: a memory cue and a hot cue with the same colour name look the same. A memory cue (new, or an existing TrackChat cue being coloured or recoloured) within 2 beats of a hot cue the track keeps or gets takes that hot cue's colour, when it is one of the 8 memory cue colours (otherwise the scheme's). `mix_zones` now colours Drop and Chorus red and the nearest countdown point (16 bars left, 16 bars before) pink, instead of pink and red: the maintainer wants drops red, and red was taken by the countdown. `recolour=true` with `max_existing_cues=null` moves earlier cues to it. | Mismatches came from spots whose memory cue had another name (older names such as Intro end or 32 bars left) or whose hot cue the user coloured. One spot, one colour. |
| D-45 | **Every colour configurable, schemes pictured, a configure walkthrough** (maintainer's requests 2026-12-15, T47). `[cues] custom_colours` maps a point to a colour over the chosen scheme: a role (Intro, Intro end, Verse, Build, Drop, Breakdown, Chorus, Bridge, Outro), a countdown point ("16 bars left") or a lead-in ("16 bars before"), keys any case, colours the eight shared ones. One map colours memory and hot cues alike. A fixed scheme stays choosable and the map goes over it (`Scheme.with_custom`); a map naming every point is a fully custom scheme. Lead-ins and countdown points with the same count no longer have to share a colour. Call arguments merge over the saved map; `save_cue_settings` merges and drops points given as `"scheme"`. Countdown and lead-in counts were already lists; the walkthrough asks about 32, 16 and 8 each. `list_cue_colour_schemes` returns an SVG per scheme (`core/cue_svg.py`): a fixed example track (136 bars, Intro, Up, Chorus, Down, Up, Chorus, Outro, high mood) run through `_track_cues` with the user's other settings, so the picture shows what planning would add; hex values approximate Rekordbox's. The `configure` skill asks one topic at a time and saves only the changes. A hand-written `[cues.*]` subtable is replaced by `[cues]`'s inline table on save. | The maintainer asked for builds orange and 16-bar lead-ins yellow without the 16 bars left countdown changing, which fixed schemes couldn't do. A picture shows a scheme faster than a table. |

## 3. Architecture

```text
┌──── Claude desktop app (chat) ───────┐
│ skills/*/SKILL.md  (workflow prose)  │
│        │  MCP tool calls (stdio)     │
└────────┼─────────────────────────────┘
         ▼
┌──────────── trackchat (Python process) ───────────────────┐
│ server.py        MCP wiring only: registers tools, maps errors   │
│ tools/           one module per tool group; validates I/O        │
│   │                                                              │
│   ├─► core/      PURE: filter, keys (Camelot), ordering,         │
│   │              duplicates, stats, smart-list mapping           │
│   ├─► safety/    plans (token store), backup, lock, changelog    │
│   └─► library/   ADAPTER: the only code that imports             │
│                  pyrekordbox / rekordbox_edit                    │
│                  session · fingerprint · index · reads ·         │
│                  writes_rbe · writes_prb · schema_check          │
└────────┼─────────────────────────────────────────────────────────┘
         ▼
  master.db (SQLCipher) + masterPlaylists6.xml   ← Rekordbox's files
  <user_data_dir>/trackchat/{config.toml, backups/, changes.jsonl}
```

Rules:

- `core/` does no I/O and doesn't import the libraries. Everything there
  has unit tests.
- Only `library/` imports `pyrekordbox` or `rekordbox_edit` (NFR-05). A
  lint rule (ruff `banned-api`) enforces this.
- `tools/` never touches the ORM. It works with Pydantic models from
  `models/`.

## 4. Repository layout

```text
.claude-plugin/plugin.json      # name "trackchat" (D-25); skills only (D-27)
skills/
  find/SKILL.md  edit/SKILL.md  playlist/SKILL.md
  prep-set/SKILL.md  clean-tags/SKILL.md  health-check/SKILL.md
  setup/SKILL.md
src/trackchat/
  __main__.py  server.py  config.py  errors.py  doctor.py
  desktop.py   # `trackchat desktop install|uninstall` (D-26, FR-85)
  models/      query.py track.py plan.py playlist.py smart.py status.py
  core/        filter.py keys.py ordering.py duplicates.py stats.py smart.py
               textsearch.py values.py   # T30: fuzzy_text (§9.9), list_values (§9.10)
  library/     session.py fingerprint.py index.py reads.py
               writes_rbe.py writes_prb.py schema_check.py
  safety/      plans.py backup.py lock.py changelog.py
  tools/       status.py search.py playlists.py edit.py tags.py
               hygiene.py ordering.py safety.py
scripts/
  make_fixture.py          # FR-70–74
  gen_tool_reference.py    # NFR-07
  check_no_tracked_db.py   # FR-72
tests/
  unit/                    # core/, models/, safety/ with fakes
  integration/             # library/ + tools/ against the fixture
  fixtures/                # git-ignored; built by `make fixture`
docs/  requirements.md library-survey.md specification.md tool-reference.md
pyproject.toml  uv.lock  .python-version (3.13)  Makefile  LICENSE (MIT)  README.md  CLAUDE.md
```

### Plugin manifest

Since T29 the plugin carries **skills only** (D-27): no `mcpServers`, no
hooks. The desktop app's chat loads a plugin's skills and ignores its
local servers, so the server is connected separately (next section).

```json
{
  "name": "trackchat",
  "displayName": "TrackChat",
  "version": "0.5.0",
  "description": "Skills for TrackChat ... Needs the TrackChat server on your computer (see the README) ...",
  "license": "MIT",
  "icon": "./.claude-plugin/icon.png"
}
```

Notes:

- The plugin runs nothing, so the directory review has no launcher, hook
  or bundled server to check. The README says the skills need the server.
- Until T29 the manifest started the server with `uv run --project
  ${CLAUDE_PLUGIN_ROOT} --frozen` and a venv in `${CLAUDE_PLUGIN_DATA}`
  (D-14). **Measured in T1** with that command: cold start 5.9 s, warm
  starts 0.35–0.40 s, first tool call 30–40 ms. The desktop entry skips the
  uv sync step, so it starts at least as fast as the warm figure.
- A `userConfig` option for `db_path` is not used: config.toml (§5) stays
  the single source.

### Desktop app entry (D-26, FR-85)

`trackchat desktop install` writes this into the desktop app's
`claude_desktop_config.json` (macOS `~/Library/Application Support/Claude/`,
Windows `%APPDATA%\Claude\`, elsewhere `$XDG_CONFIG_HOME/Claude/`;
`TRACKCHAT_DESKTOP_CONFIG` or `--config` overrides it):

```json
{
  "mcpServers": {
    "trackchat": {
      "command": "<absolute path of the Python that ran the command>",
      "args": ["-m", "trackchat"],
      "env": { "PATH": "<PATH of the shell that ran the command>" }
    }
  }
}
```

- An absolute command, because apps opened from the Dock don't get the
  shell's PATH. PATH is copied so the server finds FFmpeg (FR-45).
- The same entry works from any install: `uv tool install` (the standard
  route), a checkout's `.venv`, or the plugin's venv (allowed, with a
  warning that removing the plugin removes it). A `uvx` or `uv run --with`
  environment under uv's cache is refused.
- An unchanged entry writes nothing. An unreadable file, or one whose
  `mcpServers` is not an object, is left alone and the command exits 1.
- `uninstall` removes only `mcpServers.trackchat`, and drops an empty
  `mcpServers`. Neither command opens the Rekordbox library.
- Verified 2026-12-09 on macOS: the generated entry, started from `/` with
  only `HOME` and its own `env`, completes the MCP handshake and lists all
  tools.

### Dependencies (pinned exactly, NFR-05)

| Package | Why | Notes |
| --- | --- | --- |
| `rekordbox-edit==0.13.3` | Edit, import, remove, convert | Brings in pyrekordbox 0.4.4, pydantic 2, platformdirs, filelock, mutagen, sqlcipher3-wheels (via pyrekordbox) |
| `pyrekordbox==0.4.4` | Listed explicitly so an RBE upgrade can't silently move it | Must equal RBE's pin |
| `mcp==2.3.0` | MCP server SDK | `mcp.server.MCPServer`, `@server.tool(annotations=…)`, `ToolError`, and `mcp.Client(server)` for in-process tests (D-20, settles Q-13). Needs pydantic ≥ 2.12 |

Python: `.python-version` pins **3.13**. `requires-python = ">=3.11,<3.14"`.
`sqlcipher3-wheels` 0.5.7 has 3.13 wheels for macOS arm64. T1 checks
macOS x86-64 and Windows x64 too.

Dev dependencies: pytest, pytest-cov, ruff, mypy. No others without
approval.

## 5. Configuration

`<user_data_dir>/trackchat/config.toml`. The environment variable
`TRACKCHAT_DATA_DIR` moves the whole data folder (config, backups,
change log); tests use it. Every key is optional:

| Key | Default | Meaning |
| --- | --- | --- |
| `writes_enabled` | `false` | FR-03. `apply_plan` is refused while this is false. Only the user turns it on (D-28): `trackchat writes on` in a terminal, or `enable_writes` after they click **Turn on writes** in a dialog the server opens outside the chat. `disable_writes` and `trackchat writes off` turn it off. Both rewrite only this line, keep the rest of the file, and undo a change that would leave the file invalid. |
| `db_path` | auto | FR-01 override. Path to `master.db`. |
| `backup_keep` | `20` | FR-53. Number of plugin backups to keep. |
| `bulk_threshold` | `50` | FR-55. Above this many tracks, `apply_plan` needs `confirm_count`. |
| `page_size` | `50` | NFR-04. Maximum rows per response. |
| `bpm_tolerance_pct` | `6` | FR-15, FR-34. BPM window for "compatible". |
| `plan_ttl_minutes` | `15` | FR-51. |
| `debug_log` | `false` | NFR-11. Writes a log file to `user_log_dir`. Only this log may contain paths or titles. |
| `import_folder` | `~/Music/TrackChat Imports` | FR-90. Where `extract_zip` creates a folder per zip. |
| `cue_colour_scheme` | `mix_zones` | FR-107. The cue colour scheme used when a call names none: `mix_zones`, `energy`, `sections` or `club`. `[cues] colour_scheme` wins over it. |
| `[cues]` | see D-41 | FR-113. `hot_cue_pattern`, `colour_scheme`, `memory_cues` (`every_phrase` or `sections`), `bars_left` ([32, 16]), `sections` (for `sections`; build, drop, breakdown, chorus), `intro_end` (true), `lead_in_bars` ([32, 16], D-42), `lead_in_to` (`hot_cues` or `every_phrase`, D-43), `memory_at_hot_cues` (true, D-43), `custom_colours` ({}, an inline table of point to colour, D-45). Saved by `save_cue_settings`; call arguments override. |

`get_library_status` reports the config path and whether writes are on,
so Claude can tell the user how to enable them.

The config is re-read on every `apply_plan` and `get_library_status` call.
The user doesn't have to restart the server after turning writes on. An
invalid file (bad TOML, unknown key, wrong type) puts the server in
read-only mode, and `get_library_status` names the problem. It doesn't
crash the server.

## 6. Library adapter (`library/`)

### 6.1 Sessions

- **Read handle:** one `Rekordbox6Database` per server process, opened
  lazily (with `path=db_path` if configured). Reads are allowed while
  Rekordbox is running (pyrekordbox only logs a warning). The read handle
  is **read-only by convention**: no code assigns to ORM attributes through
  it (D-17). A unit test enforces this with a registry spy.
- **Opening** needs no key setup: pyrekordbox 0.4.4 has the SQLCipher key
  built in. If opening fails, the server starts anyway: `get_library_status`
  returns `LIBRARY_NOT_FOUND` with the paths it tried, and every other tool
  returns the same error.
- **Fingerprint** (`fingerprint.py`): `(local_usn, master.db mtime+size,
  -wal mtime+size, masterPlaylists6.xml mtime)`. `local_usn` comes from
  `db.get_local_usn()`. Before each tool call the server recomputes it. If
  it has changed, the server reopens the read handle and rebuilds the
  index. This catches edits made in Rekordbox between calls. A reopen is
  needed, not just a re-query: the SQLAlchemy identity map returns stale
  objects for rows it has already loaded (survey, "SQLite behaviour").
  Both rekordbox-edit 0.13.3 and `db.commit()` advance `local_usn`, so
  every write path changes the fingerprint.
- **Process detection:** `rekordbox_running = get_rekordbox_pid() != 0`,
  plus `psutil` for `rekordboxAgent` (D-22). Both are computed per call;
  scanning the process list takes about 50 ms.
- **Write handle:** a fresh `Rekordbox6Database` opened inside
  `apply_plan`, used for one plan, then closed together with its engine
  (`db.close(); db.engine.dispose()`, as rekordbox-edit's tests do so that
  Windows releases the file).
- **Test override:** `open_library(path, unlock=False)` lets tests open the
  unencrypted fixture.
- **Threading:** MCP tool handlers may run concurrently. Every library
  call runs on **one dedicated worker thread** (`Runtime.run`, a
  single-worker executor), because a SQLAlchemy Session and pyrekordbox's
  tracker are not thread-safe, and the SQLCipher connection should stay on
  one thread.
- **Fingerprint reads use Core SQL**, not `db.get_local_usn()`, which goes
  through the ORM identity map and can return a stale count.
- **Schema check** uses `PRAGMA table_info`, not SQLAlchemy reflection
  (which warns about Rekordbox's column types).

### 6.2 Schema check (NFR-10)

On open, `schema_check.py` checks that every table and column the plugin
reads or writes exists, using the list in `library/required_schema.py`.
If any are missing, the server starts **read-only**:
`get_library_status` shows `mode: "read_only_unknown_schema"` and lists
what is missing, and `apply_plan` returns `UNSUPPORTED_SCHEMA`. The
Rekordbox DB version (`djmdProperty.DBVersion`) is reported but not
used to gate. The check also confirms that `agentRegistry` has a
`localUpdateCount` row, because both USN paths need it.

### 6.3 Track index (D-06)

`index.py` builds a `list[IndexedTrack]` with one query over
`DjmdContent`, outer-joined to artist, album, genre, label, key, colour,
and the My Tag and playlist link tables (collected per track).
`IndexedTrack` is a frozen dataclass holding the fields in Section 7.2 and
normalised search strings (casefolded, accents stripped). It is rebuilt
when the fingerprint changes. Target: under 1.5 s for 20k tracks on a
recent Mac (NFR-03). This is measured in the integration suite, scaled
from fixture size, and in a manual benchmark against the real library.

Value conversions, which live in one place (`index.py`). Sources are in
the survey's "Database values" table:

| Field | Source | Conversion |
| --- | --- | --- |
| `bpm` | `DjmdContent.BPM` (int) | `BPM / 100`. `0` or NULL becomes `None` (not analysed) |
| `key` | `DjmdKey.ScaleName` via `KeyID` | **Either notation, depending on the library** (survey): classic in RBE's sample and Camelot in the maintainer's, plus stray spellings such as `3a`. `core/keys.py` parses both, case-insensitively. `KeyID` of `'0'` or NULL, or a `ScaleName` that can't be parsed, becomes `None` and is counted in `get_library_status.unparsed_keys` |
| `colour` | `DjmdColor.Commnt` via `ColorID` | As stored (Pink, Red, Orange, Yellow, Green, Aqua, Blue, Purple). `'0'`/NULL becomes `None` |
| `added` | `StockDate` (`YYYY-MM-DD`) | `date.fromisoformat`. This is Rekordbox's "Date Added". `DateCreated` is the file's birth time, kept as `file_created` in `TrackDetail` |
| `play_count` | `DJPlayCount` (VARCHAR) | `int()`, with blank or NULL becoming 0 |
| `length_s` | `Length` | Seconds |
| `rating` | `Rating` | 0–5 stars (confirmed) |
| `format` | `FileType` | `{0,1: mp3, 3: mp4, 4: m4a, 5: flac, 11: wav, 12: aiff}`. Anything else becomes `unknown` |
| `analysed` | `Analysed` | `bool(Analysed)` |

The track index **excludes** rows whose `rb_local_deleted` is non-zero
and tracks that come from
streaming services (`ServiceID != 0`; out of scope per the brief).
The tombstone filter is essential, not defensive: half the maintainer's
track rows are tombstones that pyrekordbox and RBE both return (survey,
"Soft-deleted rows"). The same filter applies to playlists, My Tags and
every count in `get_library_status`.

### 6.4 Rules for PRB writes (`writes_prb.py`)

These rules apply to every write that doesn't go through rekordbox-edit:

1. **One commit per plan** (D-16). Never call `remove_from_playlist`,
   `update_content_path` or `update_content_filename`. Our own
   `_remove_songs(playlist, song_rows)` deletes the rows, then renumbers the
   remaining `TrackNo` values to `1..n` in order, and sets their
   `updated_at`.
2. **Clear the tracker before executing** (D-17), and commit with
   `db.commit()` (default `autoinc=True`). That call also saves
   `masterPlaylists6.xml`. Never use `db.session.commit()` for PRB plans,
   or a created playlist would be missing from the XML.
3. **Special playlists are invisible.** `list_playlists` hides IDs
   `100000` and `200000`, and every playlist action refuses them with
   `NOT_FOUND`.
4. **Folder delete is guarded by the plugin.** pyrekordbox deletes
   descendants without asking, so the plan for `delete` lists every
   descendant playlist and its track count. A non-empty folder needs
   `recursive=true` in the action.
5. **Relational fields follow RBE's rule** (survey): `Remixer` and
   `OriginalArtist` get or create a `DjmdArtist` row by exact name (with
   `db.add_artist`), and never rename a shared row. An artist row left with
   no references is **not** deleted in v1. Deleting it would need RBE's
   check across all six foreign keys, which is private API. The plan says
   so in a warning.
6. **Key** is set only to an existing `DjmdKey` row (a lookup, never a
   create), and the plan carries the re-analysis warning (FR-24).
   **Colour** is set only to an existing `DjmdColor` row, or `'0'` to
   clear it.
7. **Swapping a copy in a playlist** (`replace_track`, T26) never edits a
   `DjmdSongPlaylist` row's `ContentID`. It removes the old entry (rule 1)
   and adds the new track with `add_to_playlist` at the old position, so
   each row is one pyrekordbox already knows how to write.
7. **New rows** get `ID = str(db.generate_unused_id(Table))` and
   `UUID = str(uuid4())`, are added with `db.add()` so the tracker sees
   them, and fill in the empty-value constants Rekordbox uses (survey)
   rather than NULL.

### 6.5 USB stick reader (`device/`, D-30)

`device/stick.py` finds sticks: mounted volumes (`/Volumes/*` on macOS,
`D:` to `Z:` on Windows, `/media/$USER/*` and `/run/media/$USER/*`
elsewhere) with `PIONEER/rekordbox/export.pdb`. `compare_usb` takes a
volume name or path, or uses the only stick plugged in.

`device/pdb.py` reads `export.pdb` as bytes (pure; no imports beyond the
standard library). From the header's table pointers it walks each table's
page chain (`next_page` until `last_page`), skips index pages (flags bit
0x40), and reads row groups of 16 from the page end: the low 13 bits of the
u32 at 0x18 give the row slots, and a present-flags word per group skips
deleted rows. Strings are DeviceSQL short ASCII, long ASCII (0x40) or long
UTF-16LE (0x90). Decoded: track rows (title, IDs into the artist, album,
genre, label and key tables, comment, file path, tempo ×100, length,
rating, bitrate, sample rate, file size, date added, analysis path),
playlist tree rows and playlist entries (ordered by entry index). Anything
unexpected raises `PdbError`, which the tool reports as `INVALID_INPUT`.
Offsets follow Deep Symmetry's `rekordbox_pdb.ksy` and are checked on the
maintainer's stick (survey).

### 6.6 Analysis reader (`library/anlz.py`, D-35)

Reads a track's `.DAT` (via `AnalysisDataPath` under the share folder) and
the `.EXT` beside it, read-only. The file is walked by tag header (`PMAI`
file header, then type, header length, tag length) and only `PQTZ` (beat
number 1–4, tempo × 100, time in ms, 8 bytes each) and `PSSI` (mood, end
beat, then 24-byte entries: index, beat, kind) are decoded. A `PSSI` whose
mood isn't 1–3 is unmasked first (the XOR mask Rekordbox applies on export).
Phrase names by mood: high: Intro, Up, Down, Chorus, Outro; mid: Intro,
Verse 1–6, Bridge, Chorus, Outro; low: Intro, Verse 1–2, Bridge, Chorus,
Outro.

## 7. Data models (`models/`)

All models are Pydantic v2 with `extra="forbid"`. Tool input and output
JSON Schemas and `docs/tool-reference.md` are generated from them
(NFR-07).

### 7.1 `TrackQuery` (FR-10)

All set fields are AND'd together. Values within a list field are OR'd.
Text matching is a case- and accent-insensitive substring match.

| Field | Type | Meaning |
| --- | --- | --- |
| `text` | `str?` | Every word must appear in title, artist, album or comment |
| `fuzzy_text` | `str?` | Ranked, typo-tolerant match over title, artist, album, genre, label and comment (§9.9, FR-86). Results come best first unless `sort` is set, and `TrackPage.scores` gives each track's score. **Refused by every plan tool** (`INVALID_INPUT`): close spellings match too, so a change must name its tracks with `track_ids` |
| `title`, `artist`, `album`, `genre`, `label`, `comment` | `list[str]` | Substring match on that field |
| `bpm_min`, `bpm_max` | `float?` | Inclusive |
| `bpm_include_half_double` | `bool=false` | Also match ½× and 2× of the range |
| `keys` | `list[str]` | Camelot (`8A`) or classic (`Am`, `A minor`, `G#m`, `Abm`). Enharmonic spellings are equal. Invalid values give `INVALID_INPUT` |
| `compatible_with_key` | `str?` | Expands to the key's compatible set (§9.1) |
| `rating_min`, `rating_max` | `int 0–5?` | |
| `colours` | `list[str]` | Matched against colour names |
| `my_tags_all`, `my_tags_any`, `my_tags_none` | `list[str]` | My Tag names |
| `in_playlists` | `list[str]` | Playlist path `"Folder/Sub/Name"` or a unique name. An ambiguous name gives `AMBIGUOUS_PLAYLIST` listing the paths |
| `not_in_any_playlist` | `bool=false` | |
| `formats` | `list[Format]` | `mp3, mp4, m4a, flac, wav, aiff, unknown`, from `FileType` (§6.3). `m4a` covers AAC and ALAC, because both use `FileType` 4 |
| `analysed` | `bool?` | Filter on the `Analysed` flag |
| `added_after`, `added_before` | `date?` | |
| `played_since`, `not_played_since` | `date?` | In / not in a history session created on or after the date (FR-81, T23) |
| `play_count_min`, `play_count_max` | `int?` | `play_count_max: 0` means never played |
| `length_min_s`, `length_max_s` | `int?` | |
| `track_ids`, `exclude_track_ids` | `list[str]` | |
| `sort` | `list[SortSpec]` | Keys: `bpm, key, artist, title, added, rating, play_count, length`, each `asc` or `desc`. Default: `artist, title` |
| `limit` | `int 1–page_size` | Default `page_size` |
| `offset` | `int ≥0` | |

### 7.2 Track views

- **`TrackSummary`** (FR-12): `id, artist, title, bpm, key (camelot,
  classic), genre, rating, colour, length_s, added, play_count`.
- **`TrackDetail`** (FR-13): the summary fields plus `album, label,
  composer, remixer, original_artist, comment, isrc, release_year,
  track_no, disc_no, format, bitrate, sample_rate, path,
  file_exists, file_created, analysed, my_tags, playlists (paths),
  hot_cue_count, memory_cue_count, last_played, history_count`.
- **`TrackPage`**: `total, offset, tracks: list[TrackSummary],
  query_echo` (the filters that were set, normalised: keys in Camelot and
  the applied limit, so Claude can show what it searched for, FR-11).
- `TrackSummary.key` is Camelot and `key_classic` the classic name.
  Membership filters (`in_playlists`, `not_in_any_playlist`) count regular
  playlists; `in_playlists` also accepts a smart playlist (evaluated with
  pyrekordbox, tombstones dropped) or a folder (everything below it).

### 7.3 `Plan` (FR-50, FR-51)

```text
Plan
  token: str              # secrets.token_urlsafe(16)
  kind: PlanKind          # track_edit | my_tags | playlist | relink | remove | import | convert | restore
  summary: str            # one line, e.g. "Set Genre = 'Deep House' on 37 tracks"
  affected_count: int
  changes: list[Change]   # first page_size only; the full list is kept server-side
  skipped: list[Skip]     # {track_id, reason}: RBE SkipReason passed through (survey lists the values),
                          # plus plugin reasons: already_in_playlist, not_in_playlist, key_not_found, colour_not_found
  warnings: list[str]     # e.g. "Key may be overwritten by Rekordbox re-analysis"
  needs_count_confirmation: bool   # affected_count > bulk_threshold
  needs_file_delete_confirmation: bool
  backs_up_share_files: bool       # D-19: remove, relink, convert
  writes_enabled: bool
  expires_at: datetime

Change  {track_id?, label, field, before, after}   # label = "Artist – Title" or playlist path
```

### 7.4 Errors

The server raises `ToolError(f"{code}: {message}")` (D-20). The tool
result then has `is_error=True` and its text is
`Error executing tool <name>: <CODE>: <message>`; the SDK adds that prefix
to every `ToolError` (survey). Skills look for the code after the prefix. Error
messages stay under 2,000 characters, because Claude Code keeps only the
first and last 5,000 characters of a longer error. Codes, from
`errors.py`:

`REKORDBOX_RUNNING`, `WRITES_DISABLED`, `PLAN_NOT_FOUND`, `PLAN_EXPIRED`,
`PLAN_STALE` (the library changed since planning), `CONFIRMATION_REQUIRED`,
`NOT_FOUND`, `AMBIGUOUS_PLAYLIST`, `INVALID_INPUT`, `UNSUPPORTED_SCHEMA`,
`LIBRARY_NOT_FOUND`, `LOCKED` (another writer holds the plugin or RBE
lock), `FFMPEG_MISSING`, `APPLE_MUSIC_UNAVAILABLE` (not macOS, Automation
permission refused, Music not answering), `WRITE_FAILED` (includes the
backup ID to restore from). Any other exception is caught at the tool boundary, logged with its
traceback to stderr, and re-raised as `ToolError("INTERNAL: …")`. The model
never sees a bare "Error executing tool".

**Mapping from upstream errors:** `RekordboxRunningError` and pyrekordbox's
"Rekordbox is running" `RuntimeError` → `REKORDBOX_RUNNING`.
`rekordbox_edit.errors.DatabaseBusyError` and `filelock.Timeout` →
`LOCKED`. `rekordbox_edit.errors.InputError` → `INVALID_INPUT`. Everything
else raised during apply → `WRITE_FAILED`.

## 8. Tool catalogue

Tool names are `verb_noun`. "R" means read-only and "P" means it creates
a plan. `apply_plan` is the only tool that writes.

**Output size:** Claude Code warns above 10,000 tokens per tool result and
by default saves results over 25,000 tokens (or 50,000 characters) to a
file instead of showing them inline. NFR-04's cap (50 rows, about 8 KB)
keeps every response well below both limits. *Measured in T4:* the SDK's
default text copy of a result is JSON indented by two spaces, so the tool
boundary returns its own `CallToolResult` with compact JSON text (nulls
omitted) and the full `structured_content`. A 50-track page is then about
11 KB (roughly 3k tokens), not 8 KB; `query_echo` lists only the filters
that were set. Responses that could grow
(`check_library`, `list_playlists`, `get_library_stats`) are paged or
depth-limited too.

**Progress (FR-98, D-33):** `apply_plan`, `extract_zip`,
`add_to_apple_music`, `compare_apple_music`, `compare_usb` and
`check_library` call `progress.step(message)` at each stage. Each step is
logged to stderr, sent as a `notifications/progress` (count so far, no
total, the message) when the call carried a `progressToken`, and returned in
the result's `steps` list. `apply_plan`'s steps are: the checks passed; the
backup (files and size); the backup saved; old backups pruned (if any);
writing (the plan summary) or restoring; what was written; the change ID
and how to undo it. A result model opts in by having a `steps` field;
others are unchanged.

### 8.1 Status and search

| Tool | R/P | FR | Input → Output | Backed by |
| --- | --- | --- | --- | --- |
| `get_library_status` | R | FR-01–03, NFR-10 | – → `{mode, db_path, rekordbox_running, rekordbox_agent_running, writes_enabled, config_path, config_problem, db_version, track_count, playlist_count, last_backup, schema_issues, hints, server_version}`. Counts are live rows only (no tombstones, specials or folders). `hints` are plain-language next steps. Never fails for a missing library: `mode` is `no_library` | PRB `get_rekordbox_pid`, psutil, adapter |
| `search_tracks` | R | FR-10–12, FR-86 | `TrackQuery` → `TrackPage` (`scores` aligned with `tracks` when `fuzzy_text` is set) | index + `core/filter.py`, `core/textsearch.py` |
| `list_values` | R | FR-87 | `{field: genre\|artist\|album\|label\|remixer\|my_tag\|colour\|key\|format\|year\|comment_word, contains?, scope: TrackQuery?, sort=count\|name, offset, limit=100 (≤200), exact_spelling=false}` → `{field, total, offset, values: [{value, count}], suggestions, scope_echo}` | `core/values.py` (§9.10) |
| `get_track` | R | FR-13 | `{track_id}` → `TrackDetail` | PRB reads |
| `list_playlists` | R | FR-14 | `{under_path?, depth?, count_smart?, offset, limit≤500}` → depth-first list of `{id, name, path, kind: folder\|playlist\|smart, depth, count}`. `count` is tracks (playlist), children (folder), or matches (smart, only with `count_smart`). Names may contain `/`, so `depth` is authoritative and IDs are the unambiguous reference | index |
| `get_playlist_tracks` | R | FR-14 | `{playlist, offset, limit}` → ordered `TrackPage` | PRB `get_playlist_contents` / `get_playlist_songs` (ordered by `TrackNo`) |
| `list_my_tags` | R | FR-23 | – → tree of My Tag categories and tags, with counts | PRB `get_my_tag` |
| `find_compatible_tracks` | R | FR-15 | `{track_id, bpm_tolerance_pct?, include_half_double?, extra: TrackQuery?}` → `{seed, bpm_range, keys, total, offset, tracks: [TrackSummary + key_relation, bpm_change_pct], warnings}`. Closest first (same key, then smallest BPM change) unless `extra.sort` is set. `extra` may not set BPM or key filters. A seed without a key matches on BPM only, with a warning; one without a BPM is `INVALID_INPUT` | `core/keys.py`, `core/ordering.py` + filter |
| `get_library_stats` | R | FR-16 | `{scope: TrackQuery?}` → counts by genre (top 30, the rest as `(other)`), key, BPM bucket (5 BPM), format, rating; total length; never played; added in the last 30 days | `core/stats.py` |
| `check_library` | R | FR-40–42, FR-95, FR-96 | `{checks: [missing_files\|duplicates\|untagged\|duplicate_cues], scope?, strict_duplicates?, offset, limit, cue_tolerance_ms=10, include_memory_at_hot_cues=false}` → `{checked_tracks, totals, missing_files, duplicates: [{key, reason: same_file\|same_name\|same_audio, copies}], untagged: [{track, missing}], untagged_by_reason, duplicate_cues: [{track, remove: [{cue_id, label, position, comment, same_as}]}], duplicate_cue_count}`. `offset`/`limit` page each list separately | `core/duplicates.py`, filesystem `stat` |
| `check_gig_ready` | R | FR-80 | `{playlist, older_players?, min_bitrate=320, offset, limit}` → `{playlist, track_count, total_length_s, bpm_range, ready, totals, issues: [{position, track, format, bitrate, sample_rate, problems, blocking}], options}` | `core/gig.py`, `reads.cue_counts`, filesystem `stat` |
| `check_usb_ready` | R | FR-88 | `{playlist (folder or playlist), usb_capacity_gb?, older_players?, min_bitrate=320, offset, limit}` → `{root, playlist_count, playlists: [{path, track_count, ready, totals}] (≤200), track_count, total_bytes, total_length_s, capacity_bytes, fits, ready, totals, issues: [{track, format, bitrate, sample_rate, file_bytes, problems, blocking, playlists}], options}` | `core/usb.py` (§9.11), `reads.cue_counts`, filesystem `stat` |
| `compare_usb` | R | FR-89 | `{stick?, playlist?, offset, limit}` → `{stick, has_onelibrary, compared: export.pdb, root, stick_track_count, stick_playlist_count, in_sync, totals, playlists (only those a sync would change; `totals.same` counts the rest): [{path, kind, stick_path, status: different\|missing_on_stick, to_add, to_remove, order_differs}], only_on_stick, tracks: [{problem: not_on_stick\|file_missing\|stale, track: {id, artist, title}, stick_path (file_missing only), fields: [{field, library, stick}], playlists (up to 3), playlist_count}]}` | `device/pdb.py` (§6.5), `core/usb_compare.py` (§9.12) |
| `list_history` | R | FR-81 | `{since?, until?, offset, limit≤200}` → `{total, offset, sessions: [{id, name, date, track_count}]}`, newest first; folders are left out | `reads.history_sessions` |
| `get_history_tracks` | R | FR-81 | `{session (ID, exact name, or a date with one session), offset, limit}` → `{session, total, offset, tracks}` in play order | `reads.history_songs` |
| `match_tracklist` | R | FR-82 | `{tracklist (up to 500 lines), offset, limit}` → `{total_lines, counts, owned_track_ids, missing_lines, lines: [{line_no, input, artist, title, status: owned\|maybe\|missing, matches: [{track, score}]}]}` | `core/tracklist.py` |
| `export_playlist` | R | FR-83 | `{playlist, format: m3u8\|csv\|setlist, with_paths=true}` → `{playlist, format, track_count, total_length_s, missing_files, suggested_filename, content}`. Writes nothing: Claude saves `content` with its own file tools | `core/export.py` |
| `check_quality` | R | FR-84 | `{min_bitrate=320, scope?, offset, limit}` → `{checked_tracks, min_bitrate, low_quality, with_better_copy, in_playlists, tracks: [{track, format, bitrate, playlist_count, better_copies: [{id, format, bitrate, path}]}], scope_echo}`, fixable tracks first | `core/quality.py` |
| `order_tracks` | R | FR-34 | `{track_ids \| playlist, mode: bpm_ramp\|harmonic, direction?, peak_at?, start_track_id?}`, at most 200 tracks → `{mode, ordered: [TrackSummary], transitions: [{from_id, to_id, key_relation, bpm_change_pct, clash}], clash_count, total_length_s}` | `core/ordering.py` |

### 8.2 Plans

Every plan tool takes **`track_ids`** (D-07). The skill gets the IDs from
`search_tracks` first. To spare Claude from copying long ID lists, a plan
tool may instead take `query: TrackQuery`. The server then resolves it to
IDs at plan time and lists those IDs in the plan.

| Tool | FR | Input | Executes with |
| --- | --- | --- | --- |
| `plan_track_edit` | FR-20, 21, 22, 24 | `{track_ids\|query, field, value}` or `{…, field, match, replace}`. `match` is a plain substring (RBE `str.replace`); a `query` targets every match, ignoring `limit`/`offset` | RBE fields (`Title, Comment, ArtistName, AlbumName, ComposerName, Genre, Label, ISRC, TrackNo, DiscNo, ReleaseYear, Rating`): RBE `edit` (D-09). PRB fields (`Colour, Remixer, OriginalArtist, Key`): `writes_prb.py`. `Colour` and `Key` take a `value` only (`"none"` or `""` clears them to `'0'`); `Remixer` and `OriginalArtist` also take match/replace, and `""` clears them to NULL. Unchanged tracks are skipped as `no_change` |
| `plan_my_tags` | FR-23 | `{track_ids\|query, add: [name], remove: [name], create_missing_in?: section}`. Names resolve by unique name or `Section/Tag`; an unknown tag to add needs `create_missing_in` (the section is created if new). Removal deletes the `DjmdSongMyTag` rows, as pyrekordbox's `delete` does. Unchanged tracks are skipped as `no_change` | `writes_prb.py`: new `DjmdSongMyTag(ID=uuid4, UUID=uuid4, MyTagID, ContentID, TrackNo=None)`; new tags `DjmdMyTag(Attribute=0, ParentID=<section>, Seq=n+1)` with a 32-bit ID; sections use `Attribute=1, ParentID="root"` |
| `plan_playlist_change` | FR-30–33, 35 | A `PlaylistAction` (discriminated union, §8.3) | PRB playlist functions |
| `plan_relink` | FR-25 | `{track_ids\|query, match, replace, allow_missing=false, allow_mismatch=false}`. Skips are explained in warnings; relinking to a file whose size differs needs FFmpeg's `ffprobe` (`FFMPEG_MISSING`) | RBE `edit FolderPath` |
| `plan_remove_tracks` | FR-43 | `{track_ids, delete_files=false}`. Each change shows the track's playlist and My Tag counts; `delete_files` sets `needs_file_delete_confirmation` and warns that backups don't hold audio | RBE `remove` |
| `plan_import` | FR-44, FR-93 | `{paths, recurse=false, playlist?, my_tags?: [name], create_missing_in?: section}`. `my_tags` resolve like `plan_my_tags`'s and are added to each track the import creates, in the same apply: RBE commits the import, then the tag rows are added and committed (if tagging fails, the import stays; the backup undoes both). A folder needs `recurse=true`; the playlist is resolved like any other, then passed to RBE by name, so a name shared by two regular playlists is refused. Tags are read with mutagen (no FFmpeg) | RBE `import_tracks` |
| `plan_remove_duplicate_cues` | FR-95 | `{track_ids?\|query?, tolerance_ms=10 (0–500), include_memory_at_hot_cues=false}`; neither means the whole library. One change per track: the cues removed and the cues kept. Kind `cues` | `writes_prb.remove_cues` (§9.15) |
| `plan_merge_duplicates` | FR-97 | `{keep_track_id, remove_track_ids (1–20)}`. Changes for the kept track (playlists, My Tags, Rating, Play count, history) and one per copy removed. Kind `merge`; `share_files` of the copies are backed up | `writes_prb.merge_into`, then RBE `remove` (§9.16) |
| `plan_convert` | FR-45 | `{track_ids\|query, format_out: aiff\|wav\|flac\|mp3, delete_originals: none\|lossless\|all}`. Only lossless sources convert (others skip as `unsupported_source_format`). `delete_originals` other than `none` sets `needs_file_delete_confirmation`. **Exception to the one-transaction rule:** RBE commits each file separately, so a failure leaves earlier files converted; the plan warns, and `WRITE_FAILED` says how many were done | RBE `convert` (needs FFmpeg; refuses to plan if FFmpeg is missing) |
| `plan_restore` | FR-54 | `{backup_id}` | `safety/backup.py` |

### 8.3 `PlaylistAction` variants

| `action` | Fields | PRB call(s) |
| --- | --- | --- |
| `create` | `name, parent_path?, track_ids?` | `create_playlist` + `add_to_playlist` per track, in the given order |
| `create_folder` | `name, parent_path?` | `create_playlist_folder` |
| `create_smart` | `name, parent_path?, match: all\|any, conditions: [SmartCondition]` | `create_smart_playlist(name, SmartList(...))` |
| `add_tracks` | `playlist, track_ids, position?` | `add_to_playlist(…, track_no)`. Tracks already in the list are skipped (reported) |
| `remove_tracks` | `playlist, track_ids` | Our own removal: delete the `DjmdSongPlaylist` rows, then renumber (D-16). Tracks not in the list are skipped (reported) |
| `reorder` | `playlist, ordered_track_ids` (must be a permutation of the current list) | Set `TrackNo` to `1..n` in the given order directly, then one `registry.on_move` (`move_song_in_playlist` is buggy; survey, "Playlists") |
| `rename` | `playlist, new_name` | `rename_playlist` |
| `move` | `playlist, new_parent_path?, position?` | `move_playlist`. A folder cannot move into itself or a descendant. Moving to the top level is not supported (pyrekordbox limitation; survey, "Playlists") |
| `delete` | `playlist` (a folder must be empty unless `recursive=true`; otherwise `CONFIRMATION_REQUIRED`, and the plan lists every descendant with its track count) | `delete_playlist` |
| `duplicate` | `playlist, new_name` | create + add |
| `merge` | `sources: [playlist], target_name` | create + add, removing duplicates and keeping first-seen order |
| `replace_track` | `track_id, with_track_id, playlists?` (default: every regular playlist holding `track_id`) | per playlist, our removal of `track_id`, then `add_to_playlist(with_track_id, track_no=<its first position>)`; only the removal where `with_track_id` is already there (§6.4 rule 7, FR-84) |

`SmartCondition = {property, operator, value, value2?, unit?}`.
`property` and `operator` are the enums from `pyrekordbox.db6.smartlist`
(`Property`, `Operator`), **minus `mixName`**, which pyrekordbox cannot map
to a column. `core/smart.py` checks each combination against the same
table pyrekordbox uses (`VALID_OPS`, copied into the survey) so the error
comes back at plan time, not from `Condition.__post_init__` at apply time.
More rules:

- `IN_RANGE` needs `value2`. `IN_LAST` and `NOT_IN_LAST` need `unit`
  and a whole-number `value`. Units are `day` and `month`, the two
  pyrekordbox knows; only `month` is confirmed from Rekordbox (Q-15), so a
  `day` plan carries a warning.
- Dates are `YYYY-MM-DD`. Plain-language keys are converted to the stored
  `ScaleName` spelling before the condition is built (`8A` → `Am`).
- `myTag` values are given as My Tag names, converted to IDs, and then to
  the **signed 32-bit form** Rekordbox writes (`id - 2**32` when
  `id >= 2**31`; survey). pyrekordbox does not do this on write.
  `grouping` values are given as colour names and converted to `ColorID`.
- `bpm` values are given in real BPM and written as `round(bpm * 100)`,
  with `unit="0"`, matching what Rekordbox writes (survey).
- A round-trip test takes every condition of every smart list in the
  fixture, describes it as a `SmartCondition` (`core/smart.describe`),
  converts it back, and checks it equals what Rekordbox stored. A contract
  test checks the operator table against pyrekordbox's `VALID_OPS`.

`writes_prb.py` builds a `SmartList(logical_operator=1|2)` and calls
`add_condition(prop, operator, value_left, value_right, unit)` for each
condition, then `create_smart_playlist(name, smart_list, parent)`. The plan
for `create_smart` also runs `SmartList.filter_clause()` against the read
handle, so the preview shows how many tracks match now. pyrekordbox's
`filter_clause` raises `AttributeError` on `IN_LAST`/`NOT_IN_LAST`
(survey), so `reads.evaluate_smart` passes only the other conditions to
`filter_clause`, evaluates each `IN_LAST`/`NOT_IN_LAST` itself (the date
column read with SQL, compared in `core/smart.in_last`: on or after the
cut-off day for `IN_LAST`, before it for `NOT_IN_LAST`, never for a
missing date), and combines the sets with the list's AND/OR. Every
smart-list read (search, counts, merge) uses it, so these lists no longer
fail.

`duplicate` copies a regular playlist's tracks in order, or a smart
playlist's stored conditions unchanged. `merge` accepts regular and smart
sources (smart members as they match now, sorted by artist and title)
and refuses folders and repeated sources; the sources are not changed.

### 8.4 Apply and history

| Tool | FR | Input → Output |
| --- | --- | --- |
| `apply_plan` | FR-51–56 | `{token, confirm_count?: int, confirm_delete_files?: bool}` → `{applied: int, skipped: [Skip], backup_id, change_id}` |
| `list_backups` | FR-54 | – → `[{backup_id, created_at, reason, size}]` |
| `list_changes` | FR-56 | `{offset, limit}` → `[{change_id, at, kind, summary, affected_count, backup_id}]` |
| `enable_writes` | FR-03 | – → `{writes_enabled, outcome: enabled\|unchanged\|declined\|timed_out\|unavailable, config_path, message}`. Opens a native confirmation dialog on the user's computer (D-28); no input, so nothing Claude writes appears in it |
| `disable_writes` | FR-03 | – → the same shape, `outcome: disabled\|unchanged`. No dialog |

### 8.5 Zips and Apple Music (D-31)

| Tool | Kind | FR | Input → Output |
| --- | --- | --- | --- |
| `inspect_zip` | R | FR-90 | `{path}` → `{zip_path, audio_count, audio_bytes, other_count, unsafe_count, target_folder, entries: [{name, size, kind: audio\|other\|unsafe_path}] (≤200)}` |
| `extract_zip` | adds files | FR-90 | `{path}` → `{folder, files, not_extracted}`. Needs writes on |
| `add_to_apple_music` | adds to Music | FR-91 | `{paths (≤200)}` → `{added, already_in_music, not_added, files: [{path, status: added\|already_in_music\|unsupported_format\|missing_file\|failed, music_path, error}], import_paths}`. Needs writes on; macOS |
| `compare_apple_music` | R | FR-92 | `{added_since?, contains?, offset, limit}` → `{music_tracks, totals: {same_file, other_copy, not_in_rekordbox, video, no_file}, total, tracks: [{music_id, artist, title, album, length_s, kind, path, added}], import_paths}`, newest first; macOS |

Both tools that add files are annotated `read_only_hint=False,
destructive_hint=False`; `apply_plan` stays the only destructive tool and
the only one that writes the Rekordbox library.

### 8.6 Store shopping lists and downloads (D-34)

| Tool | FR | Arguments | Notes |
| --- | --- | --- | --- |
| `find_upgrades` (R) | FR-99 | `{target="320"\|"lossless", scope?, offset, limit}` | Lossy tracks (MP3, AAC; ALAC counts as lossless) below 320 kbps, or every lossy track. Ranked by plays + 5 × playlists + 3 × rating. Each has `search` ("artist title") and `better_copy_id` when a copy meeting the target exists (§9.8's audit). |
| `rank_artists` (R) | FR-100 | `{sort="plays"\|"tracks"\|"rated"\|"newest", include_remixers=true, min_tracks=1, scope?, offset, limit}` | Artists split from the artist (and remixer) field (§9.17), most common spelling shown, with plays, tracks, 4–5 star tracks, newest release year and up to five owned titles. |
| `match_downloads` (R) | FR-101 | `{paths: [file or folder], recurse=false, offset, limit}` | At most 500 audio files. Statuses in §9.17. Returns every `upgrade_pairs` and `import_paths`, and a page of files, upgrades first. |
| `plan_upgrade_files` (P) | FR-102 | `{pairs: [{track_id, path}], allow_length_change=false}` | At most 200. One RBE `FolderPath` edit per track (each commits; the backup covers all). RBE rewrites FileNameL, FileType, BitRate, SampleRate, BitDepth, FileSize and Length from an ffprobe of the new file (FFmpeg needed) and the ANLZ path tag; a length off by more than 1 s skips as `length_mismatch` when the track has cues or analysis. Old files stay. Kind `upgrade`. |

### 8.7 Phrases and cues (D-35)

| Tool | FR | Arguments | Notes |
| --- | --- | --- | --- |
| `get_phrases` (R) | FR-103 | `{track_id, bars_left?, intro_end=true, cue_type="memory", sections?, colour_scheme?}` | Phrases (name, beat, time, bars), cues, `would_add` (with pad and colour) and `pads_taken`. |
| `plan_phrase_cues` (P) | FR-104, FR-105, FR-107, FR-108 | `{track_ids?, query?, max_existing_cues=1, bars_left=[32,16], intro_end=true, cue_type="memory"\|"hot"\|"both", colours=true, replace_hot_cues_on?: [track_id], sections=["build","drop","breakdown","chorus"] ([] for none), colour_scheme?, recolour=false, redo_hot_cues=false}` | No tracks or query: the whole collection. Tracks with more cues than `max_existing_cues` (null: no limit; not applied to `replace_hot_cues_on` tracks) skip as `has_cues`; others as `not_analysed`, `no_beat_grid`, `no_phrases`, `unreadable_analysis`, `no_change` or `hot_cue_pads_taken` (listed in a warning with each pad's cue; with `both`, the memory cues still go ahead). One commit: removals, recolours, then adds. Kind `cues`. |
| `plan_remove_cues` (P) | FR-106 | `{track_ids?, query?, cue_type="any"\|"hot"\|"memory", pads?: [A-H], comments?: [text], on_hot_cues=false}` | One of `track_ids` or `query` is required. Every filter given must match; comments compare case-insensitively. `on_hot_cues` (FR-118): only memory point cues within 2 beats, at the track's BPM (120 if unknown), of one of the track's hot point cues; not with `cue_type` hot or `pads`. Kind `cues`. |
| `list_cue_colour_schemes` (R) | FR-107, FR-119, FR-120 | `{bars_left?, lead_in_bars?, colour_scheme?, custom_colours?, svg=true}` | Each scheme's name, title, description, source, rows (point, colour), `table` (Markdown) and `svg` (an example track's cues in its colours, D-45), `current` (config `cue_colour_scheme`), and `in_use`: `colour_scheme` (else the saved one) with the saved custom colours and the given ones over them. An unknown `colour_scheme` elsewhere is `INVALID_INPUT` naming the schemes. |
| `list_hot_cue_patterns` (R) | FR-112 | `{}` | Each pattern's name, title, description, source and `table` (Markdown), and `current`. |
| `get_cue_settings` (R) | FR-113 | `{}` | The `[cues]` settings in effect, the config path and `colour_table`, every point's colour in use. |
| `save_cue_settings` (C) | FR-113 | `{hot_cue_pattern?, colour_scheme?, memory_cues?, bars_left?, sections?, intro_end?, lead_in_bars?, lead_in_to?, memory_at_hot_cues?, custom_colours?}` | Only the given settings change; names are checked first (`INVALID_INPUT`). `custom_colours` merge into the saved ones; a point given as `"scheme"` is dropped (D-45). Rewrites only `[cues]` in config.toml. |

## 9. Core algorithms (`core/`, pure)

### 9.1 Keys (`keys.py`)

- Parse Camelot (`1A`–`12B`) and classic (`Am`, `A minor`, `F#m`, `Gb`,
  including enharmonics) into `Key(number 1–12, letter A|B)`. The
  24-entry Camelot↔classic table lives in this module and has a test
  for each entry.
- `djmdKey` isn't a fixed table, and its notation varies by library
  (survey): classic in one sample (with both `Abm` and `G#m`), Camelot in
  the maintainer's (with a stray `3a`). Reading parses every row
  case-insensitively, in either notation. Writing a key (FR-24) parses all
  rows and picks the **most-used** row that means the requested `Key`, so
  writes follow the library's own notation. If no row means that key, the
  track is skipped with `key_not_found`; the plugin never creates key rows.
- **Compatible** with `nX` means: `nX` itself, `(n±1)X` (with 12 wrapping
  to 1), and `nY` (the relative major or minor).
- `key_distance(a, b)` is the number of steps around the wheel, plus 1 if
  the letter differs. This is used to score transitions.

### 9.2 BPM

- `bpm_compatible(a, b, tol_pct, half_double)` returns true if
  `|a−b|/a ≤ tol`, or (when `half_double`) if the same holds against
  `2b` or `b/2`.

### 9.3 Ordering (`ordering.py`, FR-34, D-04)

- **`bpm_ramp`**: sort by BPM. `direction` is `up` (default), `down`, or
  `peak`. For `peak`, the BPM rises to position `peak_at` (default 70%)
  and then falls, with tracks dealt alternately to each side. Ties are
  broken by `key_distance` to the previous track, then by ID.
- **`harmonic`**: a greedy chain. Start at `start_track_id` or the lowest
  BPM. Each step picks the remaining track with the lowest
  `cost = 3·key_distance + |Δbpm%|`, preferring tracks within
  `bpm_tolerance_pct`, with ties broken by ID. The result is deterministic.
- Each transition reports `key_relation` (`same`, `±1`, `relative`,
  `clash`, or `unknown` when a key is missing) and `bpm_change_pct`.
  `clash` means the keys are not compatible, the BPM is outside
  tolerance, or either value is missing.
- Missing values: tracks without a BPM go last in `bpm_ramp`; in
  `harmonic` a missing key counts as distance 7 and a missing BPM as a
  50% change, so such tracks are picked last.

### 9.4 Duplicates and untagged (`duplicates.py`)

- **Duplicate key:** normalised `artist + title`. Normalising casefolds,
  strips accents, removes `(Original Mix)`/`(Extended Mix)` only when
  `strict=false`, and collapses whitespace. Tracks with the same resolved
  path are also grouped (case-folded for Windows-style paths); a set that
  shares a file is reported once, as `same_file`. A key the parser can't
  read (survey: `3a`) still counts as a key, not as untagged. Each group lists format, bitrate, play count and
  playlist count, so the user can choose which copy to keep.
- **Untagged:** no artist, no genre, `BPM` of 0 or NULL, `KeyID` of
  `'0'` or NULL, or `Analysed == 0`. Each finding says which of these
  apply, so "not analysed yet" (fixed in Rekordbox) is kept apart from
  "missing tags" (fixed with `plan_track_edit`).
- **Same audio (FR-96):** tracks with the same `Length` (seconds) and
  `FileSize` (bytes, both nonzero), reported as `same_audio` unless the set
  is already inside a `same_file` or `same_name` group.

### 9.5 Gig readiness (`gig.py`, FR-80)

Per position in playlist order: `missing_file` (no file on disk),
`unsupported_format` (unknown format; with `older_players`, also FLAC and
ALAC) and `sample_rate_too_high` (with `older_players`, over 48 kHz) block.
`low_bitrate` (MP3 or AAC below `min_bitrate`), `not_analysed`, `no_cues`
(no live `djmdCue` row), `no_key`, `no_bpm`, `repeated` (same track ID
again) and `duplicate` (same `duplicate_key` as an earlier track) are
warnings. An `m4a` file at 400 kbps or more is taken to be ALAC, since
`FileType` doesn't tell AAC and ALAC apart. The player limits (older
players: CDJs and XDJs before the CDJ-2000NXS2 and XDJ-1000MK2) come from
Pioneer DJ's published specs and are **not verified on hardware**.

### 9.6 Tracklist matching (`tracklist.py`, FR-82)

Each line loses a leading number, time or bullet and a trailing `[Label]`,
then splits on a spaced hyphen or dash (`Artist - Title`), or on ` by `
(`Title by Artist`). With neither, the whole line is the title. Titles drop
`(Original|Extended|Radio Mix|Edit)` and anything after `feat.`; artists
split on `,`, `&`, `and`, `x`, `vs` and `/`. Candidates are tracks sharing a
word with the line (an inverted index over title, artist and remixer words,
rarest first, at most 300). The score is 0.6 × title similarity + 0.4 ×
the best pairing of artists (difflib ratios); a line with no artist is
compared with "artists title". Owned is 0.85 or more, maybe 0.6 or more.
200 lines against 20,000 synthetic tracks took 0.9 s (T24).

### 9.7 Playlist export (`export.py`, FR-83)

`m3u8`: `#EXTM3U`, then `#EXTINF:<seconds>,<artist> - <title>` and the
stored `FolderPath` for each track. `csv`: `position, artist, title, bpm,
key (Camelot), key_classic, genre, length (m:ss), rating, path`, written
by the `csv` module. `setlist`: the playlist path, a "N tracks, h:mm:ss"
line, then `N. <key> <bpm>  <artist> - <title>  (<m:ss>)`. A regular
playlist keeps its order; a smart playlist is sorted by artist and title.
At most 2,000 tracks. The tool returns the text, and Claude saves it, so
`apply_plan` stays the only tool that writes.

### 9.8 Quality audit (`quality.py`, FR-84)

Low quality: MP3 or AAC (not ALAC, §9.5) with a known bitrate below
`min_bitrate`. A better copy has the same `duplicate_key` (§9.4), a
different ID, a file on disk, and is lossless (FLAC, WAV, AIFF, ALAC) or
lossy at a higher bitrate. Copies sort lossless first, then by bitrate.
The fix is a `replace_track` playlist plan per track; metadata stays with
the old copy, which the plan says.

### 9.9 Ranked text search (`textsearch.py`, FR-86, T30)

`TextIndex` is built from the track index on first use and kept on the
`LibraryIndex`, so it is rebuilt exactly when the index is (fingerprint,
D-06). It maps every word (`normalise`, then letters and digits) of six
fields to the tracks holding it, with the best field weight: title and
artist 1.0, genre 0.8, album and label 0.7, comment 0.6.

A query word matches a library word: exactly (1.0); as its prefix (0.9);
inside it (0.75, two letters or more); or, for four letters or more, by
spelling: candidates share at least a third of the word's padded letter
trigrams and differ in length by at most 3, and score `0.85 × ratio` when
difflib's ratio is at least 0.75. A track's score is the mean, over query
words, of its best match × field weight, rounded to 3 places. A track must
match all of one or two query words, and `n − n // 3` of more. Stop words
(`the`, `and`, `feat` …) are dropped when other words remain.

The ranking is a pure-Python inverted index, not SQLite FTS5: FTS5's
trigram tokenizer needs every trigram present, so typos need OR queries
and custom scoring anyway, and a second store would need keeping in sync.
Measured 2026-12-09 (macOS arm64, synthetic 20,000 tracks): build 0.18 s
(0.34 s with 58,000 distinct words); queries 0.2–8 ms.

### 9.10 Field values (`values.py`, FR-87, T30)

`count_values` counts, per value, the tracks holding it (a track counts
once per value). Values are grouped by `normalise` and shown in their most
common spelling, unless `exact_spelling` keeps them apart. `my_tag` with
no scope also lists tags no track carries (count 0). `comment_word` is the
comment's words of three letters or more, digits-only words skipped.
`contains` is a normalised substring filter. When it matches nothing,
`suggestions` lists up to 10 values whose whole text or one of whose words
has a difflib ratio of at least 0.75, closest first.

### 9.11 USB readiness (`usb.py`, FR-88, T32)

The playlists are every playlist and smart playlist under the folder (or
the one playlist given). Each playlist gets `gig.check_set`, so `repeated`
and `duplicate` count per playlist and a playlist is `ready` when nothing
in it blocks. Each unique track gets `gig.track_problems` once, plus
`too_big_for_fat32` (a warning) when its file is over 4 GiB - 1. Issues
list each track once with the playlists that hold it, blocking first, then
by artist and title. `totals` counts tracks per problem, except `repeated`
and `duplicate`, which count playlist positions. `total_bytes` sums the
files that exist; `fits` is `total_bytes <= capacity × 0.95`, leaving 5%
for Rekordbox's analysis files, artwork and databases (an allowance, not a
measurement). Capacity is in decimal GB, as sticks are sold. The stick is
never read or written (D-29).

### 9.12 Library against stick (`usb_compare.py`, FR-89, T33)

**Tracks** match by file name and length (Rekordbox copies a file under its
own name), then by normalised artist and title within 1 s, each stick track
used once. **Playlists** match by path, then (with a folder given) by the
path inside that folder, then by a name only one stick playlist has; text
is compared NFC-normalised and case-folded. A playlist is `same`,
`different` (`to_add`: library tracks missing from the stick's copy, or not
on the stick at all; `to_remove`: stick entries no longer in the library's;
`order_differs` for regular playlists only, since a smart playlist's order
is arbitrary) or `missing_on_stick`. `only_on_stick` lists unmatched stick
playlists: all of them without a folder, otherwise those beside a matched
one. Per track: `not_on_stick`, `file_missing` (the stick's database lists
a file the stick lacks) and `stale` with the fields that differ (title,
artist, album, genre, comment as folded text; BPM beyond 0.05; key as a
parsed key when both parse, else as text; rating). Without a folder, only
library playlists whose path matches a stick playlist are compared.

### 9.13 Zips (`imports/zips.py`, FR-90, T34)

Members are listed without `__MACOSX/`, `._*` and `.DS_Store`. A member is
`unsafe_path` if its path is absolute, has a drive letter or a `..` part;
it is never extracted. Audio is `.mp3 .m4a .aac .mp4 .wav .aif .aiff
.flac`; anything else is `other` and stays in the zip. Refused outright:
more than 2,000 files, more than 20 GB unpacked, or a member over 50 MB
that expands more than 200×. The target is `<import_folder>/<zip name>`,
or `<zip name> 2`, `3`, ... if that exists. Files are streamed to
`<name>.part` (opened exclusive-create) and renamed, so nothing existing is
overwritten and no half-written file keeps an audio name.

### 9.14 Apple Music (`imports/apple_music.py`, `core/apple_match.py`, FR-91, FR-92, T34)

`osascript -l JavaScript` reads every file track of the Music library in
one call: persistent ID, name, artist, album, duration, kind, location and
date added (1.2 s for 2,709 tracks once Music is open; a cold start took
about 100 s while Music loaded its library). `add` runs
`Music.add(Path(p), {to: library})` per file, with the paths passed as
arguments, never in the script text, and returns each new track's
location. Files already in Music (by folded path) are not sent, and FLAC is
refused before calling Music, which can't play it. AppleScript error -1743
means the user hasn't let Claude control Music (Automation).

Matching a Music track to Rekordbox: a video is `video`, a track without a
file is `no_file`, then the same file path (NFC, case-folded) is
`same_file`, then the same normalised artist and non-empty title within
2 s is `other_copy`, otherwise `not_in_rekordbox`.

### 9.15 Duplicate cues (`cues.py`, FR-95, T35)

Per track, cues are taken in keep order (hot before memory, then the
lowest `Kind`, the earliest position, the ID). Each cue is a duplicate of
the first kept cue within `tolerance_ms` of it that is the same type and
the same shape (both points, or loops whose lengths differ by at most the
tolerance); with `include_memory_at_hot_cues`, a memory cue also
duplicates a kept hot cue. Otherwise it is kept. Writing deletes the
`djmdCue` rows (Rekordbox deletes cue rows outright, with no USN) and, for
the track's `contentCue` row, drops the matching entries from the `Cues`
JSON, writes it back compact (`separators=(",", ":")`, which re-serialises
every stored row byte for byte), and sets `rb_cue_count` and `updated_at`;
a track left with no cues loses its `contentCue` row, as Rekordbox does. A
cue that vanished since planning raises `PLAN_STALE`. Analysis-file cue
tags (`PCOB`/`PCO2`) are not rewritten: Rekordbox reads cues from the
database and rewrites the analysis cue tags on USB export (survey).

### 9.16 Merging duplicates (`writes_prb.merge_into`, FR-97, T35)

In one apply: for each regular playlist holding a copy, `replace_track`
puts the kept track at the copy's position (or just removes the copy
where the kept track is already there); the copies' My Tags the kept track
lacks are added; `djmdSongHistory` rows move to the kept track; `Rating`
becomes the highest and `DJPlayCount` the sum. That commits, then RBE
`remove` (planned afresh, `delete_source=false`) removes the copies with
their cues, analysis and artwork, which the backup holds (`share_files`).
The copies' cues are not carried over: they are time-indexed to their own
file. Smart playlists need nothing.

### 9.17 Store shopping (`upgrades.py`, `imports/audio_files.py`, FR-99 to FR-102, T37)

- **Artists:** split on `,`, `;`, `/`, and the words `vs`, `feat`, `ft`
  and `featuring` between names; not on `&` or `and` (Above & Beyond).
  "Various Artists" and similar are dropped.
- **Song key:** the set of artists and the title, normalised, without
  `(feat. …)`, `(Original Mix)` or `(Extended Mix)`.
- **Downloads:** a file's tags are read with mutagen (ID3 frames for WAV
  and AIFF); a missing artist or title is taken from an
  "Artist - Title.ext" file name, underscores as spaces. A file with the
  same song key as tracks whose length is within 1 s (or unknown) is an
  `upgrade` of the lowest-quality one if it ranks higher (lossless above
  lossy, then bitrate), else `same_or_worse`. Same key, other lengths:
  `other_version`. No key match: `new_known_artist` if any of its
  artists is credited in the library, else `new`. No artist or title:
  `unreadable`.

### 9.18 Phrase cues (`phrase_cues.py`, FR-104, T38)

Points, in this order: **Intro** at the first phrase's beat; **Intro end**
at the first phrase after the opening Intro run; **Outro** at the first
phrase of the closing Outro run; **N bars left** at `end − 4N` beats, where
`end` is `PSSI`'s end beat (capped at the grid). A point outside the grid,
or within 2 beats of an existing memory cue or a point already kept, is
dropped; hot cues don't count. Each becomes a memory cue with the point's
name as its comment, `InMsec` the beat's time and `InFrame = InMsec × 150 ÷
1000` rounded down.

**Sections (T40, D-37):** after the mix points, the start of each run of
phrases named Up (**Build**), Down (**Breakdown**) or Chorus (**Drop** on a
high-mood track, **Chorus** otherwise), for the sections asked for; the
second run of a name is "Drop 2", and so on; Verse (any "Verse N") and
Bridge too, so with all six sections (memory_cues `every_phrase`, the
default) every phrase change is a point. **Names (D-41):** each point is
named for the phrase starting on its beat, numbered across the track: the
Intro end takes the name of its phrase, and an N bars left point within 2
beats of a phrase start takes that phrase's name and beat. The bar point
goes in `also`. Two points within 2 beats are one, named for the phrase.

**Lead-ins (D-42):** with memory cues, each hot cue point of the pattern
gets memory cues `lead_in_bars` bars before it (`phrase_cues.lead_ins`),
named "N bars before <point>" or, on a phrase start, for the phrase; left
out before beat 1 or within 2 beats of any hot or memory cue, existing or
being added. With `lead_in_to = "every_phrase"` (D-43) every phrase start
is a target instead. With `memory_at_hot_cues = false` (D-43) no memory
cue goes within 2 beats of a hot cue, existing or being added.

**Hot cues (T39, D-41):** every point, with all sections, is offered to the
chosen pattern (`hot_cue_patterns.layout`), which fills pads A–H (Kinds 1,
2, 3, 5–9). `trackchat_bank`: A Intro; B first Drop or Chorus; C first
Breakdown if two or more; D second Drop or Chorus; E the one before the last
if four or more; F the last if three or more; G last Breakdown; H Outro;
empty C–F take leftover Drops and Choruses, then Breakdowns, then Builds,
by time. The other patterns are in D-41. A point already on an earlier pad
isn't used again. A point within 2 beats of an existing hot cue on any pad
is covered. A pad holding another cue is a conflict. With `redo_hot_cues`,
hot cues with a TrackChat point name are removed unless they sit on their
pattern pad within 2 beats of its point.

**Colours (D-36, D-37):** from the chosen scheme (`core/cue_schemes.py`):
one colour per point name (Intro, Intro end, Build, Drop, Breakdown,
Chorus, Outro; numbered names share their name's colour) and three for the
countdown: the smallest `bars_left` count, the next, and earlier ones.
`mix_zones`: Intro green, Intro end aqua, Build yellow, Drop and Chorus
red, Breakdown blue, Outro purple, countdown pink, orange, yellow (D-44).
A memory cue within 2 beats of a hot cue, existing or being added, takes
the hot cue's colour when memory cues have it (D-44). The user's
`custom_colours` go over the scheme (D-45): a point name sets its role's
colour, "N bars left" a countdown point's and "N bars before" a lead-in's;
counts not given keep the countdown's positional colours. An
existing cue with a TrackChat point name and no colour is coloured; with
`recolour`, one whose colour differs from the scheme is too. A memory cue's colour is `Color` 0–7 (pink, red, orange,
yellow, green, aqua, blue, purple) with `ColorTableIndex` 0; a hot cue's
is `ColorTableIndex` (pink 45, red 42, orange 38, yellow 32, green 22,
aqua 14, blue 1, purple 56) with `Color` -1 and `ActiveLoop` 0. Plain cues
keep Rekordbox's shape (`Color` -1, NULL `ColorTableIndex` and
`ActiveLoop`). The JSON entry leaves out NULL columns.

## 10. Safety model (`safety/`)

### 10.1 Plan store

- An in-process dict mapping token to `StoredPlan` (the full op list,
  `Plan`, fingerprint, created_at). It holds at most 20 plans, evicting the
  oldest. Plans expire after `plan_ttl_minutes`.
- **The store is lost when the server restarts.** This is intended:
  after a restart, Claude must plan again.

### 10.2 `apply_plan` sequence

1. Look up the token, or return `PLAN_NOT_FOUND` / `PLAN_EXPIRED`.
2. `writes_enabled` must be true, or return `WRITES_DISABLED` (FR-03).
3. Rekordbox must not be running (`get_rekordbox_pid()`), or return
   `REKORDBOX_RUNNING` (FR-52). rekordbox-edit and `commit()` check again
   themselves.
4. Recompute the fingerprint and compare it to the plan's, or return
   `PLAN_STALE` (FR-51).
5. If the plan needs a count confirmation, `confirm_count` must equal
   `affected_count` (FR-55). File deletes need
   `confirm_delete_files=true` (FR-43). Otherwise return
   `CONFIRMATION_REQUIRED`.
   - 5a. Show the plan in the approval window (FR-109, D-38) and go on
     only on the user's **Apply**; otherwise return
     `CONFIRMATION_REQUIRED` and keep the plan.
6. Take the plugin write lock: `filelock` on `<data_dir>/write.lock`,
   with a 5 s timeout (NFR-08), then RBE's `database_lock` (D-18), or
   return `LOCKED`.
7. **Back up** the files listed in D-10, plus the `share/` files from D-19
   for remove, relink and convert, to
   `backups/<UTC timestamp>-<kind>/`, with a `backup.json` holding
   reason, plan summary, the Rekordbox `DBVersion`, `local_usn`, and the
   SHA-256 of each file. Then prune to `backup_keep` (FR-53).
   - The copy is consistent because Rekordbox is closed and both locks are
     held, so nothing else writes. `-wal` and `-shm` are copied **if they
     exist**, and `backup.json` records which existed. Then step 4's
     fingerprint is checked again; if it moved during the copy, the backup
     is discarded and the call returns `PLAN_STALE`.
   - If the free disk space is less than 2× the size of the backup, the
     call fails before anything is written.
8. Open a write handle and execute:
   - RBE kinds: call the RBE function with `ops=` (D-09). It commits itself.
     Ops it reports as `db_or_fs_changed` are passed back as `skipped`.
   - PRB kinds: `RekordboxAgentRegistry.clear_buffer()` (D-17), run all ops
     following §6.4, then `db.commit()` once. On any exception,
     `db.rollback()`.
   - Always: close the session, `engine.dispose()`, and clear the tracker's
     `__update_history__`.
9. If writing fails after a partial commit, return `WRITE_FAILED` with the
   backup ID, and the skill offers `plan_restore`.
10. Append to `changes.jsonl` (FR-56), discard the plan, and mark the read
    handle stale.

### 10.3 Restore (FR-54)

`plan_restore` previews the backup's date, reason and file list, and
warns if the backup's `DBVersion` differs from the live one (Rekordbox has
been updated since). Applying it goes through the same steps 1–6: it first
backs up the current state (reason `pre-restore`), then:

1. Closes the read handle and disposes its engine, so no connection holds
   the files open (needed on Windows).
2. Copies each file to `<name>.restore-tmp` next to the live file, checks
   its hash, then `os.replace`s it over the live file.
3. **Deletes any live `-wal`/`-shm` that the backup didn't have.** A stale
   WAL left next to a restored `master.db` would be replayed onto it and
   corrupt it.
4. Restores the backed-up `share/` files to their paths.
5. Opens the result with a fresh handle and runs the schema check and a
   track count. If that fails, it restores the `pre-restore` backup the
   same way and returns `WRITE_FAILED`.

Rekordbox's own backups are never touched.

### 10.4 Change log and privacy (NFR-11)

`changes.jsonl` is local user data. It may contain titles and values,
because it is the undo history. Debug logs (off by default) may contain
paths and titles; the normal stderr log contains only counts, IDs and
error codes.

## 11. Skills

Each `SKILL.md` has frontmatter (`name`, `description`, and
`argument-hint` where useful), names the FRs it implements, and lists the
tools it uses. Skills describe the workflow only; no rule depends on a
skill being followed (requirements §1.7).

| Skill | Command | Flow |
| --- | --- | --- |
| `find` (FR-60, FR-11) | `/trackchat:find <request>` | Turn the request into a `TrackQuery` (with a mapping guide for phrases like "unplayed", "this year", "around 124", "in A minor", "mixes with X"), call `search_tracks`, show `query_echo` and the results, and offer to refine the search or make a playlist. |
| `edit` (FR-61) | `/trackchat:edit <request>` | Resolve the tracks, call `plan_track_edit` or `plan_my_tags`, show the changes table and warnings, ask "Apply?", then call `apply_plan` and report the backup ID. |
| `playlist` (FR-62) | `/trackchat:playlist <request>` | Use `list_playlists` to resolve paths, then plan the action, show it, and apply after confirmation. |
| `prep-set` (FR-63) | `/trackchat:prep-set <brief>` | Ask about length, BPM range, style, and where to save. Search, choose tracks to fill the length (summing `length_s`), run `order_tracks`, show transitions and clashes, then plan a playlist `create` and apply after confirmation. |
| `clean-tags` (FR-64) | `/trackchat:clean-tags [scope]` | Find common patterns (`(Original Mix)`, double spaces, trailing spaces, ALL CAPS, `feat.` variants, missing genre). Propose one `plan_track_edit` per pattern and apply each after confirmation. |
| `health-check` (FR-65) | `/trackchat:health-check` | Run `check_library` for all three checks, summarise, and offer relink, remove or tag fixes, each as its own plan. |
| `gig-ready` (FR-66, FR-80) | `/trackchat:gig-ready <playlist>` | Call `check_gig_ready` (asking about older players only if it matters), give the verdict, list blocking problems then grouped warnings, and offer fixes: relink, convert, remove a repeated entry; analysis and cues are fixed in Rekordbox. |
| `usb` (FR-88, FR-89, FR-80) | `/trackchat:usb <what goes on the stick>` | Agree the playlists, a folder for the stick, the players and the stick's size; build the folder with playlist plans (smart playlists for searches); run `check_usb_ready`; offer fixes; `compare_usb` with a plugged-in stick; then tell the user to sync the stick from Rekordbox (7.3+ keeps both libraries in step; CDJ-3000X needs OneLibrary, 7.2.11+). Never writes to the stick (D-29). |
| `new-music` (FR-94, FR-90–93) | `/trackchat:new-music <zip or "from Apple Music">` | Find the stage name (the one tag in My Tag section "Imported by", or ask); from a zip: `inspect_zip`, `extract_zip`, optionally `add_to_apple_music`; or `compare_apple_music`; then `plan_import` with `my_tags` and apply after confirmation. Imports Music's copy of each file. |
| `shop` (FR-99–102) | `/trackchat:shop <"upgrades", "artists" or a downloads folder>` | Upgrade list (`find_upgrades`) or artists to follow (`rank_artists`) with search phrases for the store; after downloading, `match_downloads`, then `plan_upgrade_files` for upgrades and `plan_import` for new tracks, each applied after confirmation. Never searches or downloads from a store (D-34). |
| `configure` (FR-119–121) | `/trackchat:configure [setting]` | One topic at a time: hot cue pattern, colour scheme with each scheme's picture (`svg`) and table, the user's own colours previewed in `in_use`, memory cues, each of 32, 16 and 8 bars left and before on its own, lead-ins before hot cues or every phrase, memory cues on hot cues, intro end; then `save_cue_settings` with only the changes. Never the library. |
| `cues` (FR-103–119) | `/trackchat:cues <tracks or playlist>` | Show the colour schemes as tables and let the user pick (`list_cue_colour_schemes`), agree cue type, sections and tracks, optionally show one with `get_phrases`, `plan_phrase_cues`, go through taken pads track by track and re-plan with `replace_hot_cues_on`, apply after confirmation; `plan_remove_cues` only when asked. |
| `tracklist` (FR-67, FR-82) | `/trackchat:tracklist <paste>` | Call `match_tracklist` with the pasted lines, give counts, confirm `maybe` matches with the user, list missing lines as a shopping list, and offer a playlist `create` of owned and confirmed tracks. |
| `setup` (NFR-09, FR-01, FR-03, FR-85) | `/trackchat:setup` | If TrackChat's tools are missing, list the prerequisites (uv, Rekordbox, optional FFmpeg) and give the user `uv tool install`, `trackchat doctor` and `trackchat desktop install` to run, then a restart; otherwise call `get_library_status`. Explain each status line and say how to turn writes on without doing it (D-27). |

The shared skill text says: before a slow tool (`apply_plan`, the zip
and Apple Music tools, `compare_usb`), say in one line what it is about
to do; afterwards, relay its `steps` briefly (FR-98); always show the plan before applying; never
pass `confirm_count` without the user stating the number or clearly
agreeing to it; if `WRITES_DISABLED` or `REKORDBOX_RUNNING` comes back,
explain how to fix it and stop.

## 12. Test fixture (FR-70–74, D-03)

### 12.1 `scripts/make_fixture.py`

`make setup` runs `uv sync` and then `make fixture`. If no library is
found, it prints a notice and still succeeds.

`make fixture FIXTURE_ARGS="--source DIR"` reads another copy of a
library instead of the live one. The maintainer keeps one in
`tests/fixtures/source/` (git-ignored, never opened in place). Built in T2
(2026-12-07): 63 live tracks plus 2 tombstones from that copy, in about
10 s.

1. **Copy the source files** (`master.db`, `-wal`, `-shm`,
   `masterPlaylists6.xml`) to a temporary folder, and open that copy with
   the key (FR-71). The live files are never opened. All three DB files
   must be copied together. Copying `master.db` without its `-wal` loses
   recent commits, and leaving an old `-wal` in the target folder corrupts
   the copy (RBE research). If Rekordbox is running, the copy may catch a
   write halfway through, so the script retries once and then warns, and
   still works (FR-71).
2. **Decrypt** the copy with pyrekordbox's `copy_unlocked` into a temp
   plain SQLite file.
3. **Choose tracks**, seeded (default seed `1`, N=`50` live tracks). First
   pick for coverage: at least one track per `FileType` present, per
   rating present, and per key row in use. Then **every** My-Tagged track
   (at least 3), 5 tracks in playlists, 3 with cues, 2 with history, one
   with BPM 0, one with no key, one duplicate pair if the library has one,
   and one track matching **each smart playlist** pyrekordbox can evaluate
   (so the user's test lists, such as a bpm or myTag list, always have
   members). Also 2 tombstoned rows (`rb_local_deleted = 1`) so tests can
   check they are hidden. Fill the rest at random. Coverage may push the
   total above N. The manifest records why each track was chosen
   (`roles`).
   Then **create the target** `tests/fixtures/master.db` from the plain
   copy's own `CREATE TABLE`/`CREATE INDEX` statements and copy rows with
   `INSERT … SELECT` over an attached database.
4. **Copy rows:**
   - **In full** (small reference tables): `agentRegistry`,
     `djmdProperty`, `djmdKey`, `djmdColor`, `djmdCategory`,
     `djmdMenuItems`, `djmdSort`, `djmdMyTag`, `djmdDevice`.
   - **Referenced by the chosen tracks:** `djmdContent` rows, plus their
     `djmdArtist` (all artist roles), `djmdAlbum`, `djmdGenre`,
     `djmdLabel`, `djmdCue`, `contentCue`, `contentFile`, `djmdSongMyTag`,
     `djmdSongPlaylist`, `djmdMixerParam`, the active-censor tables, and
     `djmdSongHistory` with its `djmdHistory` parents.
   - **Playlists:** those containing a chosen track, plus their ancestor
     folders, every smart playlist (they have no member rows), the special
     playlists and any tombstoned playlist.
   - **Left empty:** sampler, hot cue bank lists, related tracks, cloud
     tables, and anything not listed above.
5. Write a filtered `masterPlaylists6.xml` next to the database, holding
   only the playlists that were kept.
6. Write `tests/fixtures/manifest.json` with: seed, N, created_at,
   pyrekordbox and rekordbox-edit versions, DB version, schema hash
   (SHA-256 of sorted `table.column:type`), and row counts per table
   (FR-73).
7. **Self-check:** open a copy of the fixture with
   `Rekordbox6Database(path, unlock=False)`, run RBE `search`, and compare
   the counts to the manifest; record how many tracks each smart playlist
   matches, and build the plugin's index to check it holds every live
   track.

5a. **Analysis files (T38, D-35):** copy the chosen tracks' `.DAT` and
   `.EXT` files from the library's `share/` folder into
   `tests/fixtures/share/`, keeping their `PIONEER/USBANLZ/…` paths, so a
   copy of the fixture finds them as Rekordbox would. Only files inside
   `share/` are read, by copying; `.2EX` (3-band waveforms) is skipped. The
   manifest records `analysis_files`. Coverage also picks up to three
   tracks with a memory cue (`memory_cue` role) and the tracks of the
   three newest cue rows (`recent_cue`, T39), so a cue just set in
   Rekordbox can be studied.

Audio files are **not** copied. `FolderPath` still points at the real
files on the developer's machine.

The manifest also records, for Q-03, the full column values (minus names)
of every `djmdMyTag` and `djmdSongMyTag` row in the fixture: `Attribute`,
`ParentID` shape, the ID format (integer string or UUID), and whether
`TrackNo` is set. T15 reads these instead of guessing. It also records
the `djmdKey` spellings and the maximum `Rating`, so a library that
differs from the survey shows up.

**USB stick (T33).** `make fixture-usb [USB_ARGS="--volume /Volumes/NAME"]`
runs `scripts/make_usb_fixture.py`. It refuses while Rekordbox runs (it may
be syncing the stick), copies every file in the stick's `PIONEER/rekordbox/`
with `shutil.copy2` (no file on the stick is opened for writing), lists each
file under `/Contents` with its size in `contents.tsv` (no audio is copied),
and writes `manifest.json`, all under the git-ignored `tests/fixtures/usb/`
(about 16 MB for the maintainer's 2,721-track stick).
`tests/integration/test_usb_compare.py` skips without it. Unit tests build
synthetic `export.pdb` files (`tests/unit/pdb_builder.py`), so the reader is
tested on CI.

### 12.2 Test strategy (NFR-06)

| Layer | What | Runs in CI? |
| --- | --- | --- |
| Unit | `core/` (keys table, compatibility, ordering, filters on hand-built `IndexedTrack`s, duplicate normalisation, smart-condition validation), `models/`, `safety/` (plan store expiry, fingerprint compare, backup and prune on temp files, confirmation logic) | Yes |
| Integration | `library/` and `tools/` against a temp copy of the fixture: index build, every read tool, every plan kind, every `apply_plan` path (success, stale, running, disabled, count required), and backup/restore round trips. Rekordbox-running is simulated by patching `get_rekordbox_pid`. | No. These tests are skipped with a message when there is no fixture (FR-74) |
| MCP | Start the server in-process with the SDK's test client. List the tools, and check the schemas match `docs/tool-reference.md`. Run one call per tool group against the fixture. | Tool listing: yes. Calls: fixture only |
| Manual | Apply real changes to a backed-up copy of the full library, then open it in Rekordbox and check it. Done once per release. | No |

**Contract tests** (`tests/integration/test_upstream_contract.py`) pin
upstream behaviour the design relies on. They fail loudly on a version
bump:

- RBE `edit` accepts `dry_run=` and `ops=`, returns `db_or_fs_changed`
  for an op whose row is gone, and does **not** detect a changed field
  value (D-09). (`remove`/`import_tracks`/`convert` get the same checks
  in T16 and T18.)
- RBE writes advance `local_usn`, and `db.commit()` does too (fingerprint, §6.1).
- `db.commit()` saves `masterPlaylists6.xml` after `create_playlist`.
- No PRB plan calls `commit` more than once (D-16).
- `RekordboxAgentRegistry` buffer is empty after each apply (D-17).
- `delete_playlist` on a folder deletes its descendants, so the guard in
  §6.4 rule 4 is still needed.
- The driver sends no `BEGIN` for a `SELECT` (RBE research). If this
  changes, the "no retry needed" assumption must be revisited.
- The `djmdKey` rows parse completely with `core/keys.py`.

Tests that need missing files point `FolderPath` at nonexistent paths in
their temp copy. Convert and import tests mock RBE at the adapter
boundary; end-to-end audio tests are out of v1.

**No fixture data in committed files** (FR-72): tests assert on counts,
IDs taken from the manifest, and structure, and there are no snapshot
files with titles. `scripts/check_no_tracked_db.py` fails if git tracks
any `*.db` file or anything under `tests/fixtures/`.

### 12.3 `make check`

`ruff check` → `ruff format --check` → `mypy --strict src` →
`pytest --cov` (fails under 85% line coverage for `core/` and `safety/`)
→ `gen_tool_reference.py --check` → `check_no_tracked_db.py`.

## 13. Build plan

One task per PR, each aiming for fewer than about 400 changed lines.
Every task ends with `make check` passing.

| # | Task | Implements |
| --- | --- | --- |
| T1 | Scaffold: pyproject (pins, `.python-version`), Makefile, ruff/mypy/pytest config, `.claude-plugin/plugin.json` (D-14 env), MCP server stub on `MCPServer` with `get_library_status` returning a constant and the `ToolError` boundary (D-20), `check_no_tracked_db.py`, CI (unit tests only, macOS + Windows), LICENSE, CLAUDE.md. **Install the plugin locally from a marketplace folder and measure the cold and warm start times** | D-02, D-05, D-12–15, D-20, NFR-05, 06, 09 |
| T2 | `make_fixture.py` + manifest + `make setup`. **Confirm the survey's values against the fixture** (BPM ×100, Rating 0–5, StockDate, key notation), record the My Tag row shapes for Q-03, and update §6.3. *Done 2026-12-07; found the soft-deleted rows and the `IN_LAST` crash (survey)* | FR-70–74 |
| T3 | Adapter: session, fingerprint, schema check, config; full `get_library_status`. *Done 2026-12-07: first call 0.14 s on the full encrypted copy* | FR-01–03, NFR-10, D-11 |
| T4 | Index + `TrackQuery` + `core/filter.py` + `core/keys.py`; `search_tracks`, `get_track`. *Done 2026-12-07: index 0.195 s for 5,520 rows (2,721 live); searches 7–23 ms* | FR-10, 12, 13, NFR-03, 04 |
| T5 | `find` skill. *Done 2026-12-07; `tests/unit/test_skills.py` checks every skill's frontmatter, FR IDs and that its required tools exist* | FR-11, FR-60 |
| T6 | `list_playlists`, `get_playlist_tracks`, `list_my_tags`. *Done 2026-12-07* | FR-14 |
| T7 | *Done 2026-12-07.* Safety: plan store, backup/prune (WAL-aware), locks (D-18), tracker isolation (D-17), changelog, `apply_plan`, `plan_restore` (§10.3), `list_backups`, `list_changes` (tested with a no-op plan kind), the guard hook (D-21), and the contract tests in §12.2 | FR-50–56, D-08, D-10, D-17, D-18, D-21 |
| T8 | *Done 2026-12-07.* `plan_track_edit` for RBE fields + the `edit` skill | FR-20, 21, 61, D-07, D-09 |
| T9 | *Done 2026-12-07.* `plan_playlist_change`: create, create_folder, add, remove (own implementation, D-16), reorder, rename, move, delete (folder guard) + the `playlist` skill | FR-30–32, 62, D-16 |
| T10 | *Done 2026-12-07.* `find_compatible_tracks`, `order_tracks` | FR-15, 34 |
| T11 | *Done 2026-12-08.* `prep-set` skill | FR-63 |
| T12 | *Done 2026-12-08.* `plan_track_edit` for PRB fields (Colour, Remixer, OriginalArtist, Key) | FR-22, 24 |
| T13 | *Done 2026-12-08.* Smart playlists, duplicate, merge, and the `IN_LAST` workaround | FR-33, 35 |
| T14 | *Done 2026-12-08.* `check_library`, `get_library_stats` + the `health-check` skill | FR-16, 40–42, 65 |
| T15 | *Done 2026-12-08.* `plan_my_tags` (after Q-03) | FR-23 |
| T16 | *Done 2026-12-08.* `plan_relink`, `plan_remove_tracks`, `plan_import`, plus `share/` file backup and restore (D-19) | FR-25, 43, 44, D-19 |
| T17 | *Done 2026-12-08.* `clean-tags` skill | FR-64 |
| T18 | *Done 2026-12-08.* `plan_convert` (applying is tested only where FFmpeg is installed) | FR-45 |
| T19 | *Done 2026-12-08.* Tool reference generation in CI (`scripts/gen_tool_reference.py --check` in CI and `make check`), install docs, release packaging (Q-06: the repo is its own marketplace), plugin icon (`scripts/make_icon.py`), CI actions off Node 20 | NFR-07, 09 |
| T20 | *Done 2026-12-08.* Guided setup: `/trackchat:setup` skill, `trackchat doctor`, `SessionStart` uv check, `--no-dev` in the manifest | NFR-09, D-24 |
| T21 | *Done 2026-12-08.* Rename everything to `trackchat` (D-25) | D-25 |
| T22 | *Done 2026-12-08.* `check_gig_ready` and the `gig-ready` skill | FR-66, FR-80 |
| T23 | *Done 2026-12-08.* Play history: `list_history`, `get_history_tracks`, and `played_since` / `not_played_since` in `TrackQuery` | FR-81 |
| T24 | *Done 2026-12-08.* `match_tracklist` and the `tracklist` skill | FR-67, FR-82 |
| T25 | *Done 2026-12-08.* `export_playlist` (M3U8, CSV, setlist) and the playlist skill's export section | FR-83 |
| T26 | *Done 2026-12-08.* `check_quality`, the `replace_track` playlist action, and the health-check skill's quality section | FR-84 |
| T27 | *Done 2026-12-08.* Directory prep: `displayName` TrackChat, `keywords`, `homepage`, `documentationUrl`, `supportUrl`, `icon`; README "Privacy and data"; version 0.2.0 | NFR-09, D-25 |
| T28 | *Done 2026-12-09.* The desktop app as the standard client: `trackchat desktop install` and `uninstall`, the doctor's `desktop` line, the setup skill's desktop step, README install rewritten desktop-first; version 0.3.0 | FR-85, NFR-09, D-26 |
| T29 | *Done 2026-12-09.* Desktop chat only: plugin is skills only (no `mcpServers`, no hooks), setup skill rewritten for chat, README desktop-only, FR-57 withdrawn; version 0.4.0 | D-27, FR-85, NFR-09 |
| T30 | *Done 2026-12-09.* `fuzzy_text` (ranked, typo-tolerant search, refused by plans) and `list_values` (with `exact_spelling`); the find and clean-tags skills use them | FR-86, FR-87 |
| T31 | *Done 2026-12-09.* `enable_writes` (native confirmation dialog), `disable_writes`, `trackchat writes on\|off`; status, doctor, `WRITES_DISABLED` and the edit, playlist and setup skills offer it | FR-03, D-28 |
| T32 | *Done 2026-12-09.* USB readiness: `check_usb_ready` and the `usb` skill; research on stick formats in the survey | FR-88, D-29 |
| T35 | *Done 2026-12-10.* `duplicate_cues` and `same_audio` in `check_library`, `plan_remove_duplicate_cues`, `plan_merge_duplicates`; the health-check skill uses them | FR-95–97, D-32 |
| T34 | *Done 2026-12-10.* `inspect_zip`, `extract_zip`, `add_to_apple_music`, `compare_apple_music`, `plan_import` `my_tags`, `import_folder`, the `new-music` skill | FR-90–94, D-31 |
| T33 | *Done 2026-12-10.* `compare_usb` with TrackChat's own `export.pdb` reader; `make fixture-usb` copies a stick's database files; the `usb` skill compares before syncing | FR-89, D-30 |
| T36 | *Done 2026-12-09.* Progress: `progress.step`, `steps` in slow tools' results, MCP progress notifications, skills narrate | FR-98, D-33 |
| T37 | *Done 2026-12-10.* Store shopping: `find_upgrades`, `rank_artists`, `match_downloads`, `plan_upgrade_files`, the `shop` skill | FR-99–102, D-34 |
| T38 | *Done 2026-12-10.* Phrase cues: `library/anlz.py`, `get_phrases`, `plan_phrase_cues`, the `cues` skill; the fixture copies analysis files; version 0.5.0 | FR-103, FR-104, D-35 |
| T39 | Hot cues and colours from phrases, `replace_hot_cues_on`, `plan_remove_cues`; the fixture samples the newest cues | FR-105, FR-106, D-36 |
| T40 | Colour schemes (`list_cue_colour_schemes`, `colour_scheme`, `recolour`, config `cue_colour_scheme`) and section cues at drops, breakdowns, choruses and builds | FR-107, FR-108, D-37 |
| T41 | Approval window for every write: `dialogs.py` (shared with `enable_writes`), `safety/approval.py`, `apply_plan` step 5a; skills and instructions | FR-109, D-38 |
| T42 | Hot cues only at jump points on a fixed pad layout, builds by default, `redo_hot_cues` | FR-110, D-39 |
| T43 | Shared names where a section starts on the Intro end or a countdown point | FR-111, D-40 |
| T47 | `custom_colours`, scheme pictures (`svg`, `in_use`), `configure` skill | FR-119–121, D-45 |
| T46 | `plan_remove_cues` `on_hot_cues` | FR-118 |
| T45 | `groove_bank` pattern, `lead_in_to`, `memory_at_hot_cues`; memory cues coloured like the hot cue on their spot, `mix_zones` drops red | FR-116, FR-117, D-43, D-44 |
| T44 | Hot cue patterns (`list_hot_cue_patterns`), phrase-first names, memory cues at every phrase change, `[cues]` settings (`get_cue_settings`, `save_cue_settings`), lead-in memory cues | FR-112–115, D-41, D-42 |

Milestones: **M1, read-only and useful** (T1–T6). **M2, safe edits and
playlists** (T7–T11). **M3, full v1** (T12–T19).

## 14. Open questions

| ID | Question | Settled in |
| --- | --- | --- |
| Q-06 | Distribution: a plugin marketplace repo, or a GitHub install? *T19: the repo is its own marketplace (`.claude-plugin/marketplace.json`, plugin at `./`), so `/plugin marketplace add glyfnet/trackchat` then `/plugin install trackchat@trackchat` installs from GitHub. A separate marketplace repo can list it later without changes here. T28: the desktop app installs the package with `uv tool install git+https://github.com/glyfnet/trackchat` (D-26).* | T19, T28 |
| Q-14 | Does `rekordboxAgent` write to `master.db` while the Rekordbox app is closed (cloud sync)? If it does, `apply_plan` must refuse while it runs, not just warn (D-22). | T7, by watching `local_usn` and file mtimes with only the agent running |
| Q-15 | SmartList XML: `month` is confirmed for `IN_LAST`. Which other units exist (`day`? `week`? `year`?)? *T13 accepts `day` and `month` (what pyrekordbox evaluates), warning on `day`.* | Make a "last 7 days" smart list in Rekordbox and re-copy (needs the maintainer) |

**Settled in v0.2:** Q-04 (BPM is ×100), Q-08 (*revised 2026-12-07:*
`ScaleName` notation varies by library, so both are parsed), Q-09
(`StockDate` is "Date Added"; DB version is `djmdProperty.DBVersion`),
Q-10 and Q-16 (checked on the maintainer's library 2026-12-07: UI colour
names; Rating is 0–5), Q-03 (`djmdSongMyTag` rows from Rekordbox: uuid4 `ID`,
NULL `TrackNo`, one USN per row), and the BPM half of Q-15 (×100,
`ValueUnit="0"`),
Q-11 (D-23), Q-12 (D-14), Q-13 (D-20). The sources are in the survey.

## 15. Traceability

| Requirement | Where |
| --- | --- |
| FR-01–03 | §5, §6.1–6.2, `get_library_status`, T3; FR-03 also D-28, `enable_writes`, T31 |
| FR-10–13 | §6.3, §7.1–7.2, `search_tracks`, `get_track`, `find` skill, T4–T5 |
| FR-14 | `list_playlists`, `get_playlist_tracks`, T6 |
| FR-15, FR-34 | §9.1–9.3, `find_compatible_tracks`, `order_tracks`, T10 |
| FR-16, FR-40–42 | §9.4, `get_library_stats`, `check_library`, T14 |
| FR-20–22, FR-24 | `plan_track_edit`, T8, T12 |
| FR-23 | `plan_my_tags`, `list_my_tags`, T15 |
| FR-25, FR-43–45 | `plan_relink`, `plan_remove_tracks`, `plan_import`, `plan_convert`, T16, T18 |
| FR-30–33, FR-35 | §8.3, `plan_playlist_change`, T9, T13 |
| FR-50–56 | §10, `apply_plan`, `plan_restore`, `list_backups`, `list_changes`, D-17–19, D-21, T7 |
| FR-60–65 | §11, T5, T8, T9, T11, T14, T17 |
| FR-70–74 | §12, T2 |
| NFR-01 | No network code. Only the local DB and filesystem are used |
| NFR-02 | Python 3.11+. macOS and Windows paths via pyrekordbox and platformdirs |
| NFR-03, 04 | §6.3, §5 `page_size` |
| NFR-05 | §4 dependencies, §3 adapter rule |
| NFR-06 | §12.2–12.3 |
| NFR-07 | §7, `gen_tool_reference.py` |
| NFR-08 | §10.2 step 6, D-18, §6.1 threading |
| NFR-09 | §4 desktop app entry (D-26), D-27 |
| FR-85 | D-26, §4 desktop app entry, `desktop.py`, T28 |
| FR-86 | §7.1 `fuzzy_text`, §9.9, `search_tracks`, T30 |
| FR-87 | §9.10, `list_values`, T30 |
| FR-88 | D-29, §9.11, `check_usb_ready`, `usb` skill, T32 |
| FR-89 | D-30, §6.5, §9.12, `compare_usb`, `usb` skill, T33 |
| FR-90–94 | D-31, §8.5, §9.13, §9.14, `plan_import`, `new-music` skill, T34 |
| FR-95–97 | D-32, §9.4, §9.15, §9.16, `check_library`, `plan_remove_duplicate_cues`, `plan_merge_duplicates`, health-check skill, T35 |
| FR-98 | D-33, §8 "Progress", §11, T36 |
| FR-99–102 | D-34, §8.6, §9.17, `shop` skill, T37 |
| FR-103–104 | D-35, §6.6, §8.7, §9.18, `cues` skill, T38 |
| FR-105–106 | D-36, §8.7, §9.18, `cues` skill, T39 |
| FR-107–108 | D-37, §5, §8.7, §9.18, `cues` skill, T40 |
| FR-109 | D-38, §10.2, every skill that applies, T41 |
| FR-110 | D-39, §8.7, §9.18, `cues` skill, T42 |
| FR-111 | D-40, §9.18, `cues` skill, T43 |
| FR-112–115 | D-41, D-42, §5, §8.7, §9.18, `cues` skill, T44 |
| FR-116 | D-43, §5, §9.18, `cues` skill, T45 |
| FR-117 | D-44, §9.18, `cues` skill, T45 |
| FR-118 | §8.7, `cues` skill, T46 |
| FR-119–121 | D-45, §5, §8.7, §9.18, `configure` and `cues` skills, T47 |
| NFR-10 | §6.2 |
| NFR-11 | §5 `debug_log`, §10.4 |
| NFR-12 | D-11, D-26 (`uv tool install` keeps the package outside the plugin) |
| NFR-13 | D-20, §7.4 |
| FR-57 | *Withdrawn in T29 (D-27).* Was D-21, T7 |
