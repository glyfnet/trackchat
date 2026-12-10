---
name: playlist
description: Build and organise Rekordbox playlists by conversation, such as "make a playlist of my 124 BPM techno in the Gigs folder", "add these to Warmup", "make a smart playlist of everything added this month", "merge these two playlists" or "delete the Old folder". Always previews first and writes only after the user agrees. Use when the user asks to create, fill, reorder, rename, move or delete playlists or folders in Rekordbox.
argument-hint: <what to do with which playlist>
---

# Playlists (FR-62, FR-30 to FR-35)

Every change is two steps: `plan_playlist_change` returns a preview and a
token, the user agrees, then `apply_plan(token)` writes it.

Tools: `get_library_status`, `list_playlists`, `get_playlist_tracks`,
`search_tracks`, `plan_playlist_change`, `apply_plan`, `plan_restore`,
`export_playlist`, `enable_writes`.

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

## Steps

1. **Check the library.** Call `get_library_status` once per conversation.
   If `writes_enabled` is false, you can still plan; before applying,
   ask whether they want to turn writes on. If they say yes, tell them a
   TrackChat dialog will open on their computer, then call `enable_writes`.
   Only their click in that dialog turns writes on; never edit
   `config.toml` yourself. If they cancel, plan anyway and don't ask again
   unless they do.
   If `rekordbox_running` is true, say Rekordbox must be closed before
   applying.
2. **Find the playlist.** Use `list_playlists` (with `under_path` for one
   folder) and pass the full `path` it shows, like `"Gigs/Friday"`. A bare
   name works only when it is unique; on `AMBIGUOUS_PLAYLIST`, ask which
   one the user means.
3. **Find the tracks** with `search_tracks` (see the find skill), or
   `get_playlist_tracks` for what is already in a playlist. Show the user
   the tracks before planning.
4. **Plan** with one `action`:
   - `{"action": "create", "name": "...", "parent_path": "Gigs", "track_ids": [...]}`
   - `{"action": "create_folder", "name": "...", "parent_path": "..."}`
   - `{"action": "add_tracks", "playlist": "...", "track_ids": [...], "position": 1}`
     (omit `position` to add at the end; tracks already there are skipped)
   - `{"action": "remove_tracks", "playlist": "...", "track_ids": [...]}`
     (the tracks stay in the collection)
   - `{"action": "reorder", "playlist": "...", "ordered_track_ids": [...]}`
     (every track now in the playlist, each once, in the new order)
   - `{"action": "rename", "playlist": "...", "new_name": "..."}`
   - `{"action": "move", "playlist": "...", "new_parent_path": "...", "position": 1}`
     (omit `new_parent_path` to reorder within the same folder; moving
     to the top level is not supported, so say so if asked)
   - `{"action": "delete", "playlist": "..."}`
   - `{"action": "duplicate", "playlist": "...", "new_name": "...", "parent_path": "..."}`
   - `{"action": "merge", "sources": ["A", "B"], "target_name": "...", "parent_path": "..."}`
     (tracks in both are added once, first-seen order; sources unchanged)
   - `{"action": "create_smart", "name": "...", "parent_path": "...", "match": "all",
     "conditions": [{"property": "bpm", "operator": "in_range", "value": 120, "value2": 124},
     {"property": "myTag", "operator": "contains", "value": "Warmup"},
     {"property": "stockDate", "operator": "in_last", "value": 3, "unit": "month"}]}`.
     Properties: artist, album, albumArtist, originalArtist, bpm, grouping
     (colour name), comments, producer, stockDate (date added),
     dateCreated, dateReleased, counter (play count), fileName, genre, key,
     label, myTag (a My Tag name), rating, remixedBy, duration (seconds),
     name (title), year. Text takes equal, not_equal, contains,
     not_contains, starts_with, ends_with; numbers and dates take equal,
     not_equal, greater, less, in_range; dates also in_last and
     not_in_last with a unit of day or month. The plan says how many
     tracks match now.
5. **Show the plan**: the `summary`, the `changes` (for a delete, every
   playlist inside the folder and its track count), every `warning`, and
   the `skipped` tracks with the reason.
6. **Ask** for a clear yes, then call `apply_plan` with the token. If
   `needs_count_confirmation` is true, the user must state or agree to the
   number first; then pass `confirm_count` equal to `affected_count`.
7. **Report** what changed and give the `backup_id`.

## Exporting a playlist (FR-83)

To share, print or move a playlist, call `export_playlist` with `m3u8`
(other players and apps), `csv` (a spreadsheet; `with_paths: false` when
sharing it with someone else) or `setlist` (a printable list with key, BPM
and length). It writes nothing: save `content` with your own file tools to
the path the user names, or to `suggested_filename` in the folder they
choose. Mention `missing_files` if it isn't 0. No plan or `apply_plan` is
involved.

## Rules

- Never call `apply_plan` without showing the plan and getting a yes.
- One action per plan. For several steps, such as creating a folder and
  then a playlist in it, plan and apply them one at a time, since the
  second plan needs the folder to exist.
- Deleting a folder that is not empty fails with `CONFIRMATION_REQUIRED`.
  Tell the user what is inside it (use `list_playlists` with
  `under_path`), and only after they agree plan again with
  `"recursive": true`.
- Smart playlists can be renamed, moved, duplicated and deleted, but not
  filled: their contents come from their rules.

## Errors

Errors come back as text containing a code, after a prefix like
`Error executing tool plan_playlist_change: `.

- `NOT_FOUND`: check the path with `list_playlists`.
- `AMBIGUOUS_PLAYLIST`: ask which of the listed paths the user means.
- `INVALID_INPUT`: the message says what is wrong (for example a parent
  that is not a folder, or a reorder that does not list every track).
- `WRITES_DISABLED`, `REKORDBOX_RUNNING`, `PLAN_STALE`, `PLAN_EXPIRED`,
  `LOCKED`, `WRITE_FAILED`: handle as in the edit skill.
