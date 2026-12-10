---
name: cues
description: Add colour-coded memory cues, hot cues or both from Rekordbox's phrase analysis, at the intro, the outro countdown and every drop, breakdown and chorus; let the user pick a colour scheme from well-known DJ conventions; replace hot cues on pads the user chooses; remove cues. Also shows a track's phrases (Intro, Up, Down, Chorus, Outro). Use when the user says "add cue points from the phrases", "give my tracks intro and outro hot cues", "hot cues on the drops", "colour my cues", "which colour scheme should I use?", "remove the cues you added" or "what are the phrases in this track?".
argument-hint: <tracks, a playlist, or "all tracks with only one cue">
---

# Cues from phrases (FR-103 to FR-108)

Rekordbox's phrase analysis marks each track's Intro, Up, Down, Chorus,
Verse, Bridge and Outro. TrackChat reads it and adds cues as **memory
cues**, **hot cues** or **both**, at:

- the mix points: the start of the intro, the end of the intro, the start
  of the outro, and 32 and 16 bars before the end;
- the sections (`sections`, default all four): the start of each run of
  **Drop** (Chorus phrases of an EDM, high-mood track), **Breakdown** (Down
  phrases), **Chorus** (Chorus phrases of a vocal, mid or low-mood track)
  and **Build** (Up phrases); several phrases in a row get one cue. Repeats
  are numbered: "Drop 2". Every cue is on the first beat of a bar.
- one spot, one name: when a section starts exactly on the Intro end or a
  countdown point (the track goes straight from the intro into the drop,
  or the last breakdown is 32 bars out), both cues there are named for
  both, "Drop / Intro end" or "Breakdown / 32 bars left". The hot cue
  takes the section's colour, the memory cue the mix point's. Explain
  this if the user asks why a drop sits on the intro end: Rekordbox's
  phrase analysis puts the section there.

**Memory cues get every point. Hot cues only go where a DJ jumps to**
(D-39), never the Intro end or the countdown, on a fixed bank so the same
pad always means the same thing:

| Pad | Holds |
| --- | --- |
| A | Intro |
| B | First drop or chorus |
| C | First breakdown (when there are two or more) |
| D | Second drop or chorus |
| E | The drop or chorus before the last (four or more) |
| F | Last drop or chorus (three or more) |
| G | Last breakdown |
| H | Outro |

Pads C to F left empty take the other drops or choruses, then breakdowns,
then builds, in time order. Show this table once when hot cues come up. A
pad holding another cue is never changed unless the user says so for that
track. Hot cues TrackChat added before this layout (for example on "16
bars left") are moved only with `redo_hot_cues: true`: it removes hot cues
with TrackChat's point names that aren't in the layout, keeps the user's
own named cues, and lists each removal as a `-` line.

Tools: `get_library_status`, `list_cue_colour_schemes`, `get_phrases`,
`plan_phrase_cues`, `plan_remove_cues`, `apply_plan`, `search_tracks`,
`list_playlists`, `enable_writes`.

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

1. `get_library_status` once. If `mode` is `no_library`, pass on the
   `hints` and stop. If writes are off, say applying needs them on and
   offer `enable_writes` (a dialog opens on their computer).
2. **Colour scheme (FR-107).** Unless the user already picked one in this
   chat, call `list_cue_colour_schemes` and show every scheme: its title,
   one line of description and source, and its `table` as it is. Say
   which is `current` (used if they don't choose), that there is no
   single industry standard, and that one scheme across the library keeps
   a colour meaning one thing. Ask them to pick; pass its `name` as
   `colour_scheme` from then on. To make it the default for later chats,
   they can add `cue_colour_scheme = "<name>"` to TrackChat's config.toml
   (the path is in `get_library_status`). If they switch schemes and want
   their earlier TrackChat cues to match, plan with `recolour: true` and
   `max_existing_cues: null`. If the user has hot cues from an earlier
   TrackChat run (countdown or Intro end hot cues), offer `redo_hot_cues:
   true` with `max_existing_cues: null`.
3. Agree the cue type (`cue_type`: `memory`, `hot` or `both`) and the
   tracks: by default every track with at most one cue
   (`max_existing_cues: 1`, no `track_ids` or `query`). Tracks that
   already got TrackChat's memory cues have more than one cue: for hot
   cues on those, pass `max_existing_cues: null` with a `query` (a
   playlist). Ask whether they want other bar counts (`bars_left`, for
   example `[64, 32, 16]`), which sections (`sections`, for example
   `["drop", "breakdown", "chorus", "build"]`, or `[]` for mix points
   only), no "Intro end" (`intro_end: false`) or no colours (`colours:
   false`).
4. Optionally show one track first with `get_phrases` (same `cue_type`,
   `sections` and `colour_scheme`):
   its phrases, its cues, `would_add` and `pads_taken`.
5. `plan_phrase_cues`. Show the summary, a few tracks' `after` lists (+
   adds, colour lines recolour existing cues with these names), and the
   skipped counts with their reasons (tracks with no phrase analysis need
   Phrase turned on in Rekordbox's analysis settings and re-analysing).
6. **Taken pads:** tracks skipped as `hot_cue_pads_taken` are listed in a
   warning with what is on each pad. Go through them **track by track**:
   show what each pad holds and what would replace it, and ask. Never
   decide for the user. Plan again with the tracks they said yes to in
   `replace_hot_cues_on`; that plan lists each removed hot cue as a `-`
   line and warns REMOVED. Show those lines before asking to apply.
7. Ask, then `apply_plan` (Rekordbox must be closed). A large plan needs
   `confirm_count`: only after the user states or agrees to the number.
8. Report the steps and the backup ID. Say the cues show in Rekordbox
   next time it opens, and go to a USB stick at its next export or sync.

## Removing cues

Only when the user asks. `plan_remove_cues` needs `track_ids` or a
`query`; filter with `cue_type` (`hot`, `memory`, `any`), `pads` (A to H)
and `comments` (exact names, for example `["Intro", "Intro end",
"Outro", "32 bars left", "16 bars left", "Drop", "Drop 2", "Breakdown"]`
for the phrase cues). A name matches shared names too: "Intro end" also
removes "Drop / Intro end". Show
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
