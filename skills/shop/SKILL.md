---
name: shop
description: Shopping lists for a music store or record pool (Beatport, ZipDJ, Traxsource, Bandcamp), then putting the downloads to use. Lists low-quality tracks worth buying again and the artists whose new releases to look for, with phrases to paste into the store's search; after the user downloads, sorts the files into better copies of tracks they have and new music, and swaps the better files in. Use when the user says "which tracks should I re-buy in better quality?", "what artists should I check for new music?", "upgrade my low bitrate tracks" or "I downloaded some tracks, what are they?".
argument-hint: <"upgrades", "artists", or a downloads folder>
---

# Store shopping lists and downloads (FR-99 to FR-102)

TrackChat never searches, browses or downloads from a store: stores'
terms forbid automated selection and downloading, and the user's account
is at stake (D-34). It says what to look for; the user searches and
downloads in the store; then TrackChat sorts out what they got. Never
offer to search or download from a store, by any means.

Tools: `get_library_status`, `find_upgrades`, `rank_artists`,
`match_downloads`, `extract_zip`, `inspect_zip`, `plan_upgrade_files`,
`plan_import`, `apply_plan`, `get_track`, `enable_writes`.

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

Call `get_library_status` once. If `mode` is `no_library`, pass on the
`hints` and stop.

## A. Better copies of tracks you have

1. Ask whether "better" means 320 kbps (`target: "320"`, the default) or
   lossless (`"lossless"`: WAV, AIFF or FLAC), and whether to narrow it
   (`scope`: a genre, a playlist, played tracks).
2. `find_upgrades`. Lead with `total`, and how many are in playlists.
   Show a table: artist, title, format and bitrate, playlists, plays, and
   the `search` phrase. Point out `better_copy_id` rows: the library
   already has a good copy, so there's nothing to buy (the health-check
   skill's merge can swap it in).
3. Offer the list as plain text to work through in the store, a page at a
   time.

## B. New music from artists you play

1. `rank_artists`, sorted by `plays` unless the user wants `rated`,
   `tracks` or `newest`. Use `scope` for a genre or playlist and
   `min_tracks` to skip one-offs.
2. Show the artists with track and play counts, the newest release year,
   and a few `owned` titles so the user can skip what they have. The
   `search` phrase is the artist's name: suggest following the artist in
   the store, or filtering its search by release date.

## C. After downloading

1. Ask where the downloads are. A zip goes through `inspect_zip` and
   `extract_zip` first (they need writes on; ask before turning them on).
2. `match_downloads` with the files or folder (`recurse: true` for
   subfolders). Report `totals`, then the groups:
   - `upgrade`: a better file for a track they have (same artist, title
     and length). Show current against new quality.
   - `new_known_artist` and `new`: not in the library.
   - `other_version`: same song, a different length (another mix or
     edit); it imports as a new track, or replaces one only with
     `allow_length_change`, which can misplace cues.
   - `same_or_worse`: nothing to do. `unreadable`: no artist and title.
3. Upgrades: with the user's yes, `plan_upgrade_files` with
   `upgrade_pairs` (or the ones they chose). It needs FFmpeg. Show the
   plan (each track's before and after file) and its warnings, ask, then
   `apply_plan` (Rekordbox must be closed). Each track keeps its
   playlists, My Tags, cues, history and rating; the old files stay on
   disk. Tell them to check the beat grid and cues of upgraded tracks in
   Rekordbox, and re-analyse any that are off.
4. New tracks: `plan_import` with `import_paths` (the new-music skill
   tags them with the importer's stage name), show, ask, apply.
