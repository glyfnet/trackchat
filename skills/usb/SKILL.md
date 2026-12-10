---
name: usb
description: Get a Pioneer USB stick ready for a gig, such as "sync my Friday set and all my unplayed techno to my USB", "what's out of date on my stick?" or "will this folder fit on a 64 GB stick?". Builds a folder of playlists for the stick, checks every track will play and that it all fits, compares a plugged-in stick with the library, then tells the user how to let Rekordbox sync the stick. TrackChat never writes to the stick itself. Use when the user mentions a USB stick, syncing or exporting to USB, or CDJs reading a drive.
argument-hint: <what should go on the stick>
---

# Get a USB stick ready (FR-88, FR-89, FR-80, FR-30 to FR-33)

TrackChat prepares what goes on the stick and checks it; Rekordbox writes
the stick (D-29). A Pioneer stick carries two libraries (the older
`export.pdb` and the newer OneLibrary), and the newest players read only
OneLibrary, so only Rekordbox can be trusted to write both. TrackChat only reads the
stick (`compare_usb`). **Never offer to copy files to the stick, write
its database, or ask for access to the stick's folder.** If the user asks
why, say this plainly.

Tools: `get_library_status`, `list_playlists`, `get_playlist_tracks`,
`search_tracks`, `plan_playlist_change`, `apply_plan`, `check_usb_ready`,
`compare_usb`, `plan_relink`, `plan_convert`, `enable_writes`.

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
   If `mode` is `no_library`, pass on the `hints` and stop. If
   `writes_enabled` is false, you can still plan and check; before
   applying, ask whether they want to turn writes on, and if they say yes,
   tell them a TrackChat dialog will open on their computer, then call
   `enable_writes`. Never edit `config.toml` yourself.

2. **Agree what goes on the stick**, in one message, asking only for what
   the user hasn't said:
   - The playlists, and any searches that should become playlists ("every
     unplayed 122 to 126 BPM techno").
   - One folder to hold it all, so the stick's contents live in one place:
     suggest `USB` or the stick's name. Look for an existing one with
     `list_playlists`.
   - The players. CDJ-3000, CDJ-3000X and other current players: leave
     `older_players` off. CDJs or XDJs older than the CDJ-2000NXS2 or
     XDJ-1000MK2: set it (no FLAC or ALAC, nothing over 48 kHz).
   - The stick's size in GB, if they want to know it fits.

3. **Build the folder**, one plan at a time with `plan_playlist_change`,
   showing each preview and applying only after the user agrees
   (`apply_plan`). Rekordbox must be closed to apply.
   - `create_folder` for the stick's folder, if it doesn't exist.
   - A search becomes a playlist: prefer `create_smart` with
     `parent_path` set to the folder, so the stick picks up new matching
     tracks every time it syncs. Use `create` with `track_ids` for a fixed
     set.
   - An existing playlist: ask whether to `move` it into the folder or
     keep it where it is and `duplicate` it, then `move` the copy in. A
     duplicate doesn't follow later changes to the original.

4. **Check it** with `check_usb_ready` on the folder (with
   `usb_capacity_gb` and `older_players` from step 2). Lead with the
   verdict: **ready** or **not ready**, the number of playlists and unique
   tracks, the total size in GB (`total_bytes / 1e9`, one decimal) and,
   with a capacity, whether it fits. Then:
   - Blocking problems first (`blocking` is true), each track with the
     playlists that hold it. Page with `offset` if `issues` is cut short.
   - Warnings grouped by problem with the counts from `totals`.
   - Playlists that aren't ready, from `playlists`.

5. **Offer fixes**, each as its own plan:
   - `missing_file`: `plan_relink` if the user knows where the file went,
     or the health-check skill.
   - `unsupported_format` or `sample_rate_too_high`: `plan_convert` to
     AIFF or WAV (needs FFmpeg), or another copy of the track.
   - `too_big_for_fat32`: only matters if the stick is formatted FAT32
     (MS-DOS FAT on a Mac). Suggest a stick formatted exFAT, or
     converting that file to a smaller format.
   - Doesn't fit: drop or narrow a playlist, or use a bigger stick.
   - `not_analysed`, `no_cues`: fixed in Rekordbox (analyse, set cues)
     before syncing, so the players get beat grids and cues.
   - `repeated`, `duplicate`: a playlist `remove_tracks` for the extra
     entry.
   Run `check_usb_ready` again after fixes.

6. **Compare with the stick**, if it's plugged in (or when the user asks
   "what's out of date on my stick?"): `compare_usb` with `playlist` set
   to the stick's folder, and `stick` if several sticks are plugged in.
   Without a folder it matches playlists by path. Lead with **in sync** or
   what a sync will change:
   - Playlists `missing_on_stick` (new), `different` (with `to_add`,
     `to_remove`, or `order_differs`) and `only_on_stick` (no longer in the
     library; Rekordbox may keep them until the user deletes them from the
     stick).
   - Tracks: `not_on_stick` (will be copied), `stale` (tag changes, from
     `fields`: show library and stick values, grouped by field when there
     are many) and `file_missing` (the stick's database lists a file that
     isn't there: re-export it from Rekordbox).
   - If `has_onelibrary` is false and they play a CDJ-3000X (or XDJ-AZ,
     OPUS-QUAD, OMNIS-DUO), say the stick needs re-exporting from
     Rekordbox 7.2.11 or later, or those players won't see the library.
   Smart playlists show as `different` whenever their matches changed
   since the last sync; that's expected.

7. **Hand over to Rekordbox.** Tell the user, in short steps:
   - Open Rekordbox and plug in the stick.
   - Add the folder to the stick (drag it onto the stick in the left-hand
     tree, or use Sync Manager), unless it is already on the stick.
   - Rekordbox 7.3 and later keeps both of the stick's libraries in step
     with the computer each time the stick is plugged in. On older
     versions, export again after every change.
   - For a CDJ-3000X (or XDJ-AZ, OPUS-QUAD, OMNIS-DUO), the stick needs
     OneLibrary: use Rekordbox 7.2.11 or later. A CDJ-3000 reads either.
   - Eject the stick properly before unplugging it.

## Notes

- Changes made in TrackChat reach the stick only at the next Rekordbox
  sync. After later edits, remind the user to plug the stick in with
  Rekordbox open.
- `check_usb_ready` reads only the library and the audio files on the
  computer. `compare_usb` reads the stick's `export.pdb` (the library a
  CDJ-3000 reads), not OneLibrary; Rekordbox keeps the two in step.
- After the user syncs, `compare_usb` again should report in sync.
