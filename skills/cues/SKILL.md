---
name: cues
description: Add memory cues from Rekordbox's phrase analysis, so tracks that only have their first cue get an intro cue and several outro cues. Also shows a track's phrases (Intro, Up, Down, Chorus, Outro). Use when the user says "add cue points from the phrases", "give my tracks intro and outro cues", "set mix-out cues" or "what are the phrases in this track?".
argument-hint: <tracks, a playlist, or "all tracks with only one cue">
---

# Memory cues from phrases (FR-104, FR-103)

Rekordbox's phrase analysis marks each track's Intro, Up, Down, Chorus,
Verse, Bridge and Outro. TrackChat reads it and adds **memory cues** at:
the start of the intro, the end of the intro, the start of the outro, and
32 and 16 bars before the end. Hot cues are never touched, and nothing
is removed.

Tools: `get_library_status`, `get_phrases`, `plan_phrase_cues`,
`apply_plan`, `search_tracks`, `list_playlists`, `enable_writes`.

If these tools aren't available in this chat, don't ask for folder or file
access to Rekordbox: follow the `setup` skill instead.

Narrate slow work (FR-98): before `apply_plan` or another slow tool, say
in one line what happens next (for example "Backing up the library, then
writing the change"). Results carry `steps`, what the tool did in order:
relay them briefly, the backup included, instead of only the final count.

## Steps

1. `get_library_status` once. If `mode` is `no_library`, pass on the
   `hints` and stop. If writes are off, say applying needs them on and
   offer `enable_writes` (a dialog opens on their computer).
2. Agree the tracks: by default every track with at most one cue
   (`max_existing_cues: 1`, no `track_ids` or `query`). Narrow it with a
   `query` (a playlist, a genre) or `track_ids`. Ask whether they want
   other bar counts (`bars_left`, for example `[64, 32, 16]`) or no
   "Intro end" cue (`intro_end: false`).
3. Optionally show one track first with `get_phrases`: its phrases with
   times and lengths, its cues, and `would_add`.
4. `plan_phrase_cues`. Show the summary, a few tracks' `after` lists, and
   the skipped counts with their reasons (the warnings explain them:
   tracks with no phrase analysis need Phrase turned on in Rekordbox's
   analysis settings and re-analysing).
5. Ask, then `apply_plan` (Rekordbox must be closed). A large plan needs
   `confirm_count`: only after the user states or agrees to the number.
6. Report the steps and the backup ID. Say the cues show in Rekordbox
   next time it opens, and go to a USB stick at its next export or sync.

## Notes

- Points within two beats of an existing memory cue are left out, so
  running it again adds nothing new.
- The cues follow Rekordbox's beat grid; a track with a wrong grid gets
  cues in the wrong place. Fix the grid in Rekordbox first.
- To undo, `plan_restore` the backup (this restores the whole library as
  it was), or delete the cues in Rekordbox.
