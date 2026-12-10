---
name: clean-tags
description: Tidy track tags in the user's Rekordbox library: strip "(Original Mix)", fix double spaces, ALL CAPS titles, inconsistent "feat." spellings and missing genres, one previewed change at a time. Use when the user asks to clean up, tidy, standardise or fix messy track names, artists or genres in Rekordbox.
argument-hint: "[optional scope: a playlist, genre, or 'everything']"
---

# Clean up tags (FR-64)

Find messy patterns, then fix each pattern with its own `plan_track_edit`,
shown first and applied only after a yes.

Tools: `get_library_status`, `search_tracks`, `list_values`, `get_library_stats`,
`check_library`, `get_track`, `plan_track_edit`, `apply_plan`,
`list_changes`, `plan_restore`.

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
2. **Agree the scope.** A playlist (`in_playlists`), a genre, tracks added
   recently, or everything. For a large library suggest starting with one
   playlist or the last few months, since every page of results costs time.
3. **Find the patterns.** Search matches text ignoring case and accents,
   so use it to find candidates, then read the actual `artist` and `title`
   values in the results to confirm:
   - **Version tags**: `title: ["(original mix)"]`, and also
     `["(extended mix)"]` if the user wants those gone. Ask first: some DJs
     keep them on purpose.
   - **"feat." spellings**: search `title` and `artist` for `ft.`, `feat`,
     `featuring`, and look at how they are written. Ask which form the
     user wants (for example `feat.`).
   - **Double spaces**: look for `"  "` in the returned values.
   - **ALL CAPS** titles or artists: spot them in the results.
   - **Missing genre**: `check_library` with `checks: ["untagged"]` and the
     same `scope`, then the tracks whose `missing` includes `no_genre`.
     `list_values` with `field: "genre"` shows every genre name with its
     count, so the user can reuse one instead of creating a near-duplicate.
   - **Near-duplicate names**: `list_values` with `exact_spelling: true`
     for `genre`, `label` or `artist` lists spellings that differ only in
     case or accents ("Deep House" and "Deep house") side by side. Offer
     to set them all to the most common spelling.
4. **Report** what you found: each pattern, how many tracks, two or three
   examples. Ask which to fix and how.
5. **Fix one pattern per plan:**
   - Text inside a field: `match` + `replace`, for example
     `{"field": "Title", "match": " (Original Mix)", "replace": "",
     "query": {"title": ["(original mix)"], ...scope}}`. `match` is exact
     and case-sensitive, so make one plan per spelling you saw
     (`(Original Mix)`, `(original mix)`).
   - "feat." variants: `match: " ft. "`, `replace: " feat. "`, and so on per
     variant, on Title or ArtistName.
   - Double spaces: `match: "  "`, `replace: " "`; repeat if three or more
     spaces remain.
   - ALL CAPS, or anything that differs per track: set `value` per track
     with `track_ids` of one track. Group them into one plan only when the
     new value is the same.
   - Missing genre: `value` with the agreed genre and the `track_ids` the
     user picked. Never guess a genre without the user's say-so.
6. **Show each plan** (changes table: track, before, after; the warnings,
   such as a new Genre record being created) and apply after a yes. Then
   move to the next pattern.
7. **Report** what changed and the backup IDs. `list_changes` and
   `plan_restore` undo a step if needed.

## Rules

- One pattern per plan, so each preview is easy to check.
- Never rewrite titles wholesale or "improve" names beyond what the user
  agreed to.
- If a plan says it would change more tracks than expected, stop and look
  at the changes with the user before applying.
