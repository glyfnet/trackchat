---
name: edit
description: Edit track info in the user's Rekordbox library by conversation, such as "set the genre of these to Deep House", "strip (Original Mix) from my titles" or "rate the tracks in my Warmup playlist 4 stars". Always previews first and writes only after the user agrees. Use when the user asks to change, fix, rename, retag or rate tracks in Rekordbox.
argument-hint: <what to change>
---

# Edit track info (FR-61, FR-20 to FR-24)

Every change is two steps: a plan tool returns a preview and a token, the
user agrees, then `apply_plan(token)` writes it. The server enforces the
rules; follow them anyway so the user is never surprised.

Tools: `get_library_status`, `search_tracks`, `get_track`,
`plan_track_edit`, `apply_plan`, `list_changes`, `plan_restore`,
`plan_my_tags`, `list_my_tags`, `enable_writes`.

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
   - `writes_enabled: false`: you can still make the plan and show it.
     Before applying, ask whether they want to turn writes on. If they
     say yes, tell them a TrackChat dialog will open on their computer,
     then call `enable_writes`. Only their click in that dialog turns
     writes on; never edit `config.toml` yourself. If they cancel, don't
     ask again unless they do.
   - `rekordbox_running: true`: say Rekordbox must be closed before the
     change is applied.
2. **Find the tracks.** Use `search_tracks` (see the find skill's mapping)
   and show the user which tracks you mean. If the request names one track,
   confirm it is the right one.
3. **Plan.** Call `plan_track_edit` with the field and either:
   - `value` to set the field, for example `{"field": "Genre", "value":
     "Deep House", "track_ids": [...]}`, or
   - `match` and `replace` to replace text inside it, for example
     `{"field": "Title", "match": " (Original Mix)", "replace": "",
     "query": {"title": ["(original mix)"]}}`.
   Pass `track_ids` from the search, or a `query` when the change applies
   to every match of a search (the plan then lists every track, ignoring
   `limit`). Fields: Title, Comment, ArtistName, AlbumName, ComposerName,
   Genre, Label, ISRC, TrackNo, DiscNo, ReleaseYear, Rating (0 to 5),
   Remixer, OriginalArtist, Colour (a colour name such as Red or Aqua, or
   "none") and Key (8A or Am, or "none"; value only). A Key plan warns
   that re-analysis in Rekordbox may overwrite it: pass that on.
   For My Tags use `plan_my_tags` with `add` and/or `remove` (names from
   `list_my_tags`; "Section/Tag" if a name is in two sections). To make a
   new tag, the user must agree to it; then pass `create_missing_in` with
   the section to put it in.
4. **Show the plan.** Give the `summary`, then a table of `changes`
   (track, before, after). If `changes_total` is larger than the list,
   say how many more there are. Show every `warning` and summarise
   `skipped` (for example "3 already had that value").
5. **Ask.** "Apply this change to N tracks?" Wait for a clear yes.
6. **Apply.** Call `apply_plan` with the token.
   - If `needs_count_confirmation` is true, the user must state or clearly
     agree to the number first; then pass `confirm_count` equal to
     `affected_count`. Never pass it on your own.
7. **Report.** Say how many tracks changed, list anything skipped, and
   give the `backup_id`, which `plan_restore` can bring back.

## Rules

- Never call `apply_plan` without showing the plan and getting a yes.
- One field per plan. For several fields, make one plan each and show
  them one at a time.
- To undo a change, find it with `list_changes`, then `plan_restore` its
  `backup_id`. Restoring brings back the whole library as it was, so
  explain that later changes are lost too.

## Errors

Errors come back as text containing a code, after a prefix like
`Error executing tool apply_plan: `.

- `WRITES_DISABLED`: ask whether to turn writes on with `enable_writes`
  (as in step 1). If it returns `enabled`, apply the same token again;
  otherwise stop.
- `REKORDBOX_RUNNING`: ask the user to close Rekordbox, then apply the
  same token again if it has not expired.
- `PLAN_STALE`: the library changed since the preview. Make the plan
  again and show it again.
- `PLAN_EXPIRED` or `PLAN_NOT_FOUND`: make the plan again.
- `CONFIRMATION_REQUIRED`: ask the user to confirm the number.
- `LOCKED`: another writer is busy; wait a moment and try again.
- `WRITE_FAILED`: tell the user what failed and offer `plan_restore` with
  the backup ID in the message.
