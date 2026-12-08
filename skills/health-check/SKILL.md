---
name: health-check
description: Check the user's Rekordbox library for problems (missing audio files, duplicate tracks, tracks with missing tags or no analysis) and offer fixes, each previewed before anything is written. Use when the user asks for a library check-up, health check, clean-up overview, or "what's wrong with my library".
argument-hint: "[optional: a playlist or genre to limit the check]"
---

# Library health check (FR-65)

Run the three checks, summarise them, then fix what the user chooses, one
plan at a time.

Tools: `get_library_status`, `check_library`, `get_library_stats`,
`get_track`, `plan_track_edit`, `apply_plan`,
`plan_relink` (if available), `plan_remove_tracks` (if available).

## Steps

1. **Check the library** with `get_library_status` (as in the edit skill).
2. **Run the checks.** Call `check_library` with no `checks` (all three),
   and a `scope` if the user named a playlist, genre or other limit.
   `get_library_stats` adds useful context (size, never played).
3. **Summarise** in a few lines, using `totals`:
   - Missing files: how many tracks point at a file that isn't there. If
     many share a folder, say so: that usually means a moved drive or
     folder, which one relink fixes.
   - Duplicates: how many groups, split into `same_file` (the same file
     imported twice) and `same_name` (same artist and title, maybe
     different files or formats).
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
   - Missing files: `plan_relink` with the old and new folder, if
     available. Otherwise explain that relinking arrives in a later
     version and that Rekordbox's own relocate works meanwhile.
   - Duplicates: `plan_remove_tracks` for the copies the user doesn't
     want, if available. Otherwise list the track IDs to remove in
     Rekordbox.

## Rules

- The checks only read. Every fix goes through a plan and a yes.
- Don't remove or relink anything the user hasn't picked by name or
  group.
- Missing-file results depend on the drives connected right now: if a
  whole drive's worth is missing, ask whether it is plugged in before
  suggesting a relink.
