---
name: tracklist
description: Check a pasted tracklist (from a mix, a chart, a festival set or a friend) against the user's Rekordbox library, such as "which of these do I have?" or "make a playlist from this tracklist". Says which tracks the user owns, which are close matches to confirm, and which are missing, as a shopping list.
argument-hint: <paste the tracklist>
---

# Match a tracklist (FR-67, FR-82)

Match the lines the user pasted, show what they own and what they're
missing, and offer a playlist of the owned tracks. Matching is offline:
nothing is looked up on the internet.

Tools: `get_library_status`, `match_tracklist`, `list_playlists`, `plan_playlist_change`, `apply_plan`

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

1. If this is the first library call in the conversation, call
   `get_library_status`. If `mode` is `no_library`, pass on the `hints`
   and stop.
2. Pass the tracklist to `match_tracklist` as it was pasted, one track per
   line (up to 500). Don't clean it up first: the server strips numbers,
   times and `[Label]` itself.
3. Lead with the counts: owned, to confirm (`maybe`) and missing.
4. For `maybe` lines, show the line next to the best match (artist -
   title) and ask the user which are right. Never count a `maybe` as owned
   without their say.
5. Show the missing lines as a plain list the user can copy: the shopping
   list.
6. Offer a playlist: the `owned_track_ids` plus any `maybe` matches the
   user confirmed, in tracklist order. Plan
   `{"action": "create", "name": ..., "parent_path": ..., "track_ids": [...]}`
   with `plan_playlist_change`, show it, and call `apply_plan` only after
   the user agrees.
