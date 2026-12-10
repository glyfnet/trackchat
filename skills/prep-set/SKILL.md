---
name: prep-set
description: Build a DJ set from the user's Rekordbox library, such as "prep a 90 minute deep house warm-up from 118 to 124 BPM" or "make a 2 hour peak-time techno set in the Gigs folder". Picks tracks by style, BPM and length, orders them for smooth mixing, shows each transition, and saves a playlist only after the user agrees. Use when the user asks to prep, plan, build or order a set or mix.
argument-hint: <brief: length, style, BPM range, where to save>
---

# Prep a set (FR-63)

Pick tracks, order them so keys and tempo flow, show the transitions, then
save the result as a new playlist with the usual preview and yes.

Tools: `get_library_status`, `search_tracks`, `list_history`, `list_my_tags`,
`list_playlists`, `find_compatible_tracks`, `order_tracks`,
`plan_playlist_change`, `apply_plan`.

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

1. **Check the library** with `get_library_status`, as in the edit skill.
2. **Get the brief.** You need, and should ask for only what is missing:
   - **Length** in minutes (for example 60, 90, 120).
   - **Style**: genres, My Tags (`list_my_tags` shows the names), a
     playlist to draw from, or a few seed tracks.
   - **BPM range**, and the **shape**: steady, rising (`up`), falling
     (`down`), or a build to a peak and back (`peak`, with where the peak
     falls, default 70% of the way).
   - **Where to save**: a folder path from `list_playlists`, and a name.
     Suggest one like "2026-12-08 Warm-up 118-124" if they have none.
   Ask about all missing points in one message.
3. **Find candidates** with `search_tracks`: the style filters plus
   `bpm_min` and `bpm_max`, sorted by `rating` descending. Page through
   (with `offset`) until you have about 1.5 times the length in minutes
   of candidates (sum `length_s`). Leave out tracks with no BPM or key
   unless the user wants them, since their transitions can't be checked.
   Use `find_compatible_tracks` to fill gaps around a seed track. If the
   user wants fresh tracks ("nothing I played last time"), add
   `not_played_since` with the date of their last session from
   `list_history`.
4. **Choose tracks** to fill the length: sum `length_s` until it is
   within about one track of the target. Spread the BPMs across the range
   and avoid two tracks by the same artist in a row. Prefer higher rating
   and, unless told otherwise, mix played favourites with tracks that have
   a low `play_count`.
5. **Order** with `order_tracks`: `mode: "harmonic"` for a steady set,
   or `mode: "bpm_ramp"` with `direction` for `up`, `down` or `peak`.
   Pass the opening track as `start_track_id` if the user named one.
6. **Show the set** as a numbered table: position, artist - title, BPM,
   key, and the transition into it (key relation and BPM change), marking
   clashes. Give the total length (`total_length_s` as h:mm) and the
   `clash_count`.
7. **Fix clashes** if there are any: offer to swap a clashing track for
   one from `find_compatible_tracks` on its neighbour, then run
   `order_tracks` again on the new list. Repeat until the user is happy.
8. **Save.** Plan `{"action": "create", "name": ..., "parent_path": ...,
   "track_ids": [the ordered IDs]}` with `plan_playlist_change`, show the
   plan, and call `apply_plan` only after a clear yes. Report the new
   playlist path and the `backup_id`.

## Rules

- Never write without showing the plan and getting a yes. Steps 3 to 7
  only read the library.
- Keep the order from `order_tracks` when saving unless the user changes
  it; `track_ids` in `create` keep the order given.
- If there aren't enough tracks to fill the length, say how long the set
  can be and offer to widen the BPM range or the style.
- `order_tracks` takes at most 200 tracks, which is far more than a set.
