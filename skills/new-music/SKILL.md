---
name: new-music
description: Bring new tracks into Rekordbox, tagged with the importer's stage name. From a downloaded zip (such as a Bandcamp or Beatport download) into Apple Music and then Rekordbox, or from songs already in Apple Music that Rekordbox doesn't have yet. Use when the user says "import this zip", "add my new downloads", "what's in Apple Music that isn't in Rekordbox?" or "get my new music into Rekordbox".
argument-hint: <zip path, or "from Apple Music">
---

# New music into Rekordbox (FR-94, FR-90 to FR-93, FR-44)

Each step is shown to the user before it runs, and nothing is deleted.
TrackChat works only with files already on the computer; it downloads
nothing. Apple Music steps work on macOS only.

Tools: `get_library_status`, `list_my_tags`, `list_playlists`,
`inspect_zip`, `extract_zip`, `add_to_apple_music`, `compare_apple_music`,
`plan_import`, `apply_plan`, `enable_writes`.

If these tools aren't available in this chat, don't ask for folder or file
access to Rekordbox: follow the `setup` skill instead.

Narrate slow work (FR-98): before `apply_plan` or another slow tool, say
in one line what happens next (for example "Backing up the library, then
writing the change"). Results carry `steps`, what the tool did in order:
relay them briefly, the backup included, instead of only the final count.

Approval window (FR-109): `apply_plan` opens a TrackChat window on the
user's computer showing the plan's counts (removals in capitals) and its
first changes, and writes only when they click **Apply**. Show the full
plan in the chat first, and show it again whenever its scope changes:
the window is the last check, not the preview. Before calling it, say
"A TrackChat window will open: check it and click Apply". Cancel or no
answer fails with `CONFIRMATION_REQUIRED`: nothing was written; don't
call `apply_plan` again unless the user asks.

## 1. Check, and find the stage name

- Call `get_library_status` once. If `mode` is `no_library`, pass on the
  `hints` and stop. If `writes_enabled` is false, say every step after
  looking needs writes on; if they agree, tell them a TrackChat dialog will
  open on their computer, then call `enable_writes`. Never edit
  `config.toml` yourself.
- **Stage name.** Imports are tagged with a My Tag named after the
  importer's stage name, in a section called **Imported by**. Call
  `list_my_tags`: if "Imported by" has exactly one tag, propose it ("tag
  these as DJ Name?"). If it has several, ask which one is them. If there
  is none, ask for their stage name. Never guess it.

## 2a. From a zip

1. Ask for the zip's path if not given (downloads are usually in
   `~/Downloads`). Call `inspect_zip`. Show the audio files (count, total
   size), anything left out (artwork, `unsafe_path` entries, which are
   refused) and `target_folder`.
2. With the user's go-ahead, `extract_zip`.
3. Ask whether to add the tracks to Apple Music too (macOS). If yes,
   `add_to_apple_music` with the extracted `files`. Say the first time may
   show a macOS prompt to let Claude control Music, and that Music may take
   a minute to open. Report `added`, `already_in_music` and anything not
   added with its reason: `unsupported_format` (FLAC: Music can't play it,
   but Rekordbox can, so import the original file), `missing_file`,
   `failed`.
4. Import into Rekordbox (step 3 below) using `import_paths` from
   `add_to_apple_music`: Music may have copied the files into its own
   folder, and importing Music's copy keeps both apps on one file. Add the
   paths of any FLAC files, and use the extracted `files` instead if the
   user skipped Apple Music.

## 2b. From Apple Music

1. `compare_apple_music` (macOS). Use `added_since` (a date) or
   `contains` if the user narrowed it ("from this week", "the Bicep
   album"). Lead with the count `total` not in Rekordbox, and mention
   `totals.other_copy` (Rekordbox has another copy of the same song: not
   listed, and worth checking with the health-check skill if the user
   cares).
2. Show the tracks (artist, title, album, when added), page with `offset`,
   and let the user pick all or some.
3. Import the chosen tracks' paths (step 3).

## 3. Import into Rekordbox, tagged

1. `plan_import` with the paths, `my_tags: ["Imported by/<stage name>"]`,
   and `create_missing_in: "Imported by"` the first time (when the tag
   doesn't exist yet). Add `playlist` if the user wants the tracks in one.
2. Show the plan: how many new tracks, the tag, files skipped as
   `already_exists`, and every warning (a new My Tag or section is created
   on first use). Ask before applying.
3. `apply_plan` with the user's agreement (Rekordbox must be closed).
   Report the count and the backup ID.
4. Say Rekordbox analyses the new tracks (BPM, key, waveforms) the next
   time it opens, and that they can find them with the My Tag
   "<stage name>" or in a smart playlist on it.

## Notes

- To undo an import, restore the backup (`plan_restore`). To undo the
  Apple Music add, delete the tracks in Music. The extracted folder stays
  until the user deletes it.
- The extract folder is `import_folder` in TrackChat's config, by default
  `~/Music/TrackChat Imports`.
