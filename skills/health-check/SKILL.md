---
name: health-check
description: Check the user's Rekordbox library for problems (missing audio files, duplicate tracks, duplicate cue points, tracks with missing tags or no analysis) and offer fixes, each previewed before anything is written, including merging duplicate tracks and removing duplicate cues. Use when the user asks for a library check-up, health check, clean-up overview, "find duplicate tracks", "clean up duplicate cues" or "what's wrong with my library".
argument-hint: "[optional: a playlist or genre to limit the check]"
---

# Library health check (FR-65, FR-95 to FR-97)

Run the four checks, summarise them, then fix what the user chooses, one
plan at a time.

Tools: `get_library_status`, `check_library`, `get_library_stats`,
`get_track`, `plan_track_edit`, `apply_plan`, `plan_relink`,
`plan_remove_tracks`, `plan_restore`, `check_quality`, `plan_playlist_change`,
`plan_merge_duplicates`, `plan_remove_duplicate_cues`.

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

1. **Check the library** with `get_library_status` (as in the edit skill).
2. **Run the checks.** Call `check_library` with no `checks` (all four),
   and a `scope` if the user named a playlist, genre or other limit.
   `get_library_stats` adds useful context (size, never played).
3. **Summarise** in a few lines, using `totals`:
   - Missing files: how many tracks point at a file that isn't there. If
     many share a folder, say so: that usually means a moved drive or
     folder, which one relink fixes.
   - Duplicates: how many groups, split into `same_file` (the same file
     imported twice), `same_name` (same artist and title, maybe different
     files or formats) and `same_audio` (same length and file size under
     different tags: almost always one recording tagged twice).
   - Duplicate cues: `duplicate_cue_count` cues on `totals.duplicate_cues`
     tracks, such as hot cue B sitting exactly on hot cue A.
   - Untagged: use `untagged_by_reason`. Keep `not_analysed` (fixed by
     analysing in Rekordbox) apart from missing artist, genre, BPM or key.
   Then ask which area to look at first.
4. **Show details** for the chosen area, a page at a time (`offset`,
   `limit`). For duplicates, show each group as a small table of the
   copies: format, bitrate, length, play count, playlists, My Tags,
   date added. Suggest which copy to keep (usually the better format or
   bitrate, and the one with plays, playlists and tags), but let the user
   decide.
5. **Fix**, each as its own plan, shown first and applied only after a
   clear yes:
   - Missing tags: `plan_track_edit`, for example Genre on a group of
     tracks the user picks.
   - Not analysed, no BPM or no key: tell the user to analyse those
     tracks in Rekordbox; the plugin doesn't analyse audio.
   - Missing files: ask where the files are now, then `plan_relink` with
     `match` = the old folder (or drive) and `replace` = the new one. Show
     the skipped tracks and why. Only offer `allow_missing` or
     `allow_mismatch` if the user understands the warning that comes back.
     Relinking to a changed file needs FFmpeg (`FFMPEG_MISSING` otherwise).
   - Duplicates: `plan_merge_duplicates` with the copy the user keeps and
     the copies to remove, one group per plan. The kept copy takes the
     others' places in playlists, their My Tags, play history and play
     counts, and the highest rating; the copies' cues and analysis are not
     carried over, so suggest keeping the copy with cues (warnings say if
     it has none). Their files stay on disk. Only if the user wants the
     audio files deleted too, use `plan_remove_tracks` with
     `delete_files` instead: they must confirm that separately, and
     `apply_plan` needs `confirm_delete_files: true`. Deleted audio files
     can't be restored.
   - Duplicate cues: `plan_remove_duplicate_cues` (the whole library, or
     `track_ids` for the tracks the user picks). Show which cues go and
     which stay; mention removed cues whose comment differs. Only two cues
     of the same type count: a memory cue on a hot cue is often set on
     purpose, so pass `include_memory_at_hot_cues` only if the user asks.

## Audio quality (FR-84)

When the user asks about quality ("low bitrate", "upgrade my MP3s"), or as
an optional fourth check, call `check_quality` (default 320 kbps; use the
user's number if they give one). Report `low_quality`, `with_better_copy`
and `in_playlists`. For each track with `better_copies`, offer to swap the
best copy into its playlists: plan
`{"action": "replace_track", "track_id": <low copy>, "with_track_id": <better copy>}`
with `plan_playlist_change`, one track per plan, and apply after a yes.
Say that rating, My Tags, cues and play count stay with the old copy, and
offer to remove the old copy afterwards (as for duplicates). Tracks with
no better copy are a shopping list: offer to list them.

## Rules

- The checks only read. Every fix goes through a plan and a yes.
- Don't remove or relink anything the user hasn't picked by name or
  group.
- Missing-file results depend on the drives connected right now: if a
  whole drive's worth is missing, ask whether it is plugged in before
  suggesting a relink.
