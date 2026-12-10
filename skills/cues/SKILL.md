---
name: cues
description: Add colour-coded memory cues, hot cues or both from Rekordbox's phrase analysis, so tracks get an intro cue and several outro cues; replace hot cues on pads the user chooses; remove cues. Also shows a track's phrases (Intro, Up, Down, Chorus, Outro). Use when the user says "add cue points from the phrases", "give my tracks intro and outro hot cues", "colour my cues", "remove the cues you added" or "what are the phrases in this track?".
argument-hint: <tracks, a playlist, or "all tracks with only one cue">
---

# Cues from phrases (FR-103 to FR-106)

Rekordbox's phrase analysis marks each track's Intro, Up, Down, Chorus,
Verse, Bridge and Outro. TrackChat reads it and adds cues at: the start
of the intro, the end of the intro, the start of the outro, and 32 and 16
bars before the end, as **memory cues**, **hot cues** or **both**.

Colours, the same on memory and hot cues, so a colour always means the
same point: Intro **green**, Intro end **aqua**, 32 bars left **orange**,
16 bars left **red**, Outro **purple**. Say this to the user once.

Hot cues go on pads in time order from A (A usually already sits on the
intro and is kept). A pad holding another cue is never changed unless the
user says so for that track.

Tools: `get_library_status`, `get_phrases`, `plan_phrase_cues`,
`plan_remove_cues`, `apply_plan`, `search_tracks`, `list_playlists`,
`enable_writes`.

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
2. Agree the cue type (`cue_type`: `memory`, `hot` or `both`) and the
   tracks: by default every track with at most one cue
   (`max_existing_cues: 1`, no `track_ids` or `query`). Tracks that
   already got TrackChat's memory cues have more than one cue: for hot
   cues on those, pass `max_existing_cues: null` with a `query` (a
   playlist). Ask whether they want other bar counts (`bars_left`, for
   example `[64, 32, 16]`), no "Intro end" (`intro_end: false`) or no
   colours (`colours: false`).
3. Optionally show one track first with `get_phrases` (same `cue_type`):
   its phrases, its cues, `would_add` and `pads_taken`.
4. `plan_phrase_cues`. Show the summary, a few tracks' `after` lists (+
   adds, colour lines recolour existing cues with these names), and the
   skipped counts with their reasons (tracks with no phrase analysis need
   Phrase turned on in Rekordbox's analysis settings and re-analysing).
5. **Taken pads:** tracks skipped as `hot_cue_pads_taken` are listed in a
   warning with what is on each pad. Go through them **track by track**:
   show what each pad holds and what would replace it, and ask. Never
   decide for the user. Plan again with the tracks they said yes to in
   `replace_hot_cues_on`; that plan lists each removed hot cue as a `-`
   line and warns REMOVED. Show those lines before asking to apply.
6. Ask, then `apply_plan` (Rekordbox must be closed). A large plan needs
   `confirm_count`: only after the user states or agrees to the number.
7. Report the steps and the backup ID. Say the cues show in Rekordbox
   next time it opens, and go to a USB stick at its next export or sync.

## Removing cues

Only when the user asks. `plan_remove_cues` needs `track_ids` or a
`query`; filter with `cue_type` (`hot`, `memory`, `any`), `pads` (A to H)
and `comments` (exact names, for example `["Intro", "Intro end",
"Outro", "32 bars left", "16 bars left"]` for the phrase cues). Show
every cue listed, ask, then `apply_plan`.

## Notes

- Points within two beats of an existing cue of the same type are left
  out, so running it again adds nothing new; it only colours uncoloured
  cues with the point names (TrackChat's earlier memory cues).
- The colour numbers come from community research, not Pioneer: ask the
  user to check a track's colours in Rekordbox after the first apply.
- The cues follow Rekordbox's beat grid; a track with a wrong grid gets
  cues in the wrong place. Fix the grid in Rekordbox first.
- To undo, `plan_restore` the backup (this restores the whole library as
  it was), or delete the cues in Rekordbox.
