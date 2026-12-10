---
name: gig-ready
description: Check a Rekordbox playlist before a gig or a USB export, such as "is my Friday set ready?" or "will this play on old CDJs?". Finds missing files, formats the players can't read, low-bitrate files, tracks with no beat grid or cues, and repeated tracks. Use before the user exports a set or plays out.
argument-hint: <playlist>
---

# Gig-ready check (FR-66, FR-80)

Check one playlist and say plainly whether it is ready to play out. This
skill only reads the library. To get a whole USB stick ready (several
playlists, whether it fits), use the `usb` skill instead.

Tools: `get_library_status`, `list_playlists`, `check_gig_ready`, `get_track`, `plan_relink`, `plan_convert`, `plan_playlist_change`

If these tools aren't available in this chat, don't ask for folder or file
access to Rekordbox: follow the `setup` skill instead.

## Steps

1. If this is the first library call in the conversation, call
   `get_library_status`. If `mode` is `no_library`, pass on the `hints`
   and stop.
2. Find the playlist with `list_playlists` if the name is ambiguous.
3. Ask which players the set is for only if the user hasn't said and it
   matters: set `older_players` for CDJs or XDJs older than the
   CDJ-2000NXS2 or XDJ-1000MK2 (they can't play FLAC or ALAC, or files
   over 48 kHz). Use `min_bitrate` if the user names one (default 320).
4. Call `check_gig_ready`. Lead with the verdict: **ready** or **not
   ready**, with the track count, total length and BPM range.
5. List the blocking problems first, by position and track, then the
   warnings, grouped by problem with counts (`totals`) rather than one line
   per track when there are many. Page with `offset` if `issues` is cut
   short.
6. Offer fixes, each as its own step:
   - `missing_file`: relink with `plan_relink` if the user knows where the
     file went, or run a library health check (the health-check skill).
   - `unsupported_format` or `sample_rate_too_high`: offer `plan_convert`
     to AIFF or WAV (it needs FFmpeg), or using another copy of the track.
   - `not_analysed`, `no_cues`: these are fixed in Rekordbox (analyse the
     tracks, set cues); the plugin doesn't write analysis.
   - `repeated`, `duplicate`: offer a playlist `remove` for the extra
     position.
