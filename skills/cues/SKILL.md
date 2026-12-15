---
name: cues
description: Add colour-coded memory cues, hot cues or both from Rekordbox's phrase analysis, at every phrase change and the outro countdown, named for the phrase; let the user pick a hot cue pattern from published guides and a colour scheme, saved for every chat; replace hot cues on pads the user chooses; remove cues. Also shows a track's phrases (Intro, Up, Down, Chorus, Outro). Use when the user says "add cue points from the phrases", "give my tracks intro and outro hot cues", "hot cues on the drops", "colour my cues", "which colour scheme should I use?", "how should my hot cue pads be laid out?", "save my cue settings", "remove the cues you added" or "what are the phrases in this track?".
argument-hint: <tracks, a playlist, or "all tracks with only one cue">
---

# Cues from phrases (FR-103 to FR-118)

Rekordbox's phrase analysis marks each track's Intro, Up, Down, Chorus,
Verse, Bridge and Outro. TrackChat reads it and adds cues as **memory
cues**, **hot cues** or **both**.

**Names (D-41):** every cue is named for the phrase that starts on its
beat: Intro, **Build** (Up), **Drop** (Chorus of an EDM, high-mood track),
**Breakdown** (Down), **Chorus** (Chorus of a vocal track), **Verse**,
**Bridge**, Outro; repeats are numbered ("Drop 2"), and several phrases in
a row get one cue. A bar-count point ("16 bars left") keeps its own name
only where no phrase starts; on a phrase start it takes the phrase's name,
shown in the plan as `[also 16 bars left]`. The intro end is always a
phrase start, so it is named for that phrase. Every cue sits on the first
beat of a bar.

**Memory cues** (`memory_cues`): `every_phrase` (default) puts one at
every phrase change, plus the bar points; `sections` only the intro, the
outro, the bar points and the sections listed. Older CDJs reportedly show
only 10 memory cues per track from a USB stick; mention `sections` if the
user plays those.

**Lead-ins (FR-115):** memory cues also go 32 and 16 bars before each
hot cue point of the pattern (`lead_in_bars`; `[]` for none), named "32
bars before Drop 2", where no hot or memory cue already marks the spot.
On a phrase start they're named for the phrase. They're added whenever
memory cues are, even when the hot cues themselves aren't. With
`lead_in_to: "every_phrase"` they go before every phrase change instead
(FR-116); on tracks whose phrases are 16 or 32 bars long most of those
spots are phrase starts already, so few extra cues appear.

**Memory cues on hot cues (FR-116):** by default a memory cue also goes
where a hot cue is. `memory_at_hot_cues: false` leaves those out, so each
spot has one cue: the hot cue. When both are kept, the memory cue takes
the hot cue's colour (FR-117), so one spot shows one colour.

**Hot cues** follow a **pattern** (`list_hot_cue_patterns`), each from a
published hot cue guide, so the same pad does the same job on every
track: `trackchat_bank` (default, all eight pads), `groove_bank` (A
Intro, B groove, C first drop, D first breakdown, E–F other drops, G last
drop, H Outro), `four_jobs`,
`six_sections`, `mix_template`, `time_order`. A pad whose point a track
doesn't have stays empty. A pad holding another cue is never changed
unless the user says so for that track. Hot cues TrackChat added under
an earlier layout are moved only with `redo_hot_cues: true`: it removes
hot cues with TrackChat's names that aren't in the pattern, keeps the
user's own named cues, and lists each removal as a `-` line.

**Saved settings (FR-113):** the pattern, colour scheme, memory cue
coverage, bar points, sections, intro end, lead-ins and memory cues on
hot cues are kept in TrackChat's
config.toml (`get_cue_settings`), so every chat uses them. Arguments to
a single plan override them for that plan only.

Tools: `get_library_status`, `get_cue_settings`, `list_hot_cue_patterns`,
`list_cue_colour_schemes`, `save_cue_settings`, `get_phrases`,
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
2. **Settings (FR-112, FR-113, FR-107).** Call `get_cue_settings`. If
   the user hasn't chosen before (the pattern and scheme are the
   defaults and they haven't said they're happy with them), or asks to
   change: call `list_hot_cue_patterns` and `list_cue_colour_schemes`
   and show each pattern and scheme with its title, one line of
   description, its source and its `table` as it is. Say there is no
   single standard and that one pattern and one scheme across the library
   keep a pad and a colour meaning one thing. Ask them to pick, and ask
   about memory cues (`every_phrase` or `sections`), the bar points before
   the end, the lead-ins (`lead_in_bars`; before hot cues or every
   phrase change, `lead_in_to`) and whether memory cues go where hot cues
   are (`memory_at_hot_cues`).
   Then `save_cue_settings` with **only** what they chose, and say it
   applies to every chat from now on. Never save a choice they didn't
   make. If they switch colour scheme and want their earlier TrackChat
   cues to match, plan with `recolour: true` and `max_existing_cues:
   null`; if they switch pattern, offer `redo_hot_cues: true`.
3. Agree the cue type (`cue_type`: `memory`, `hot` or `both`) and the
   tracks: by default every track with at most one cue
   (`max_existing_cues: 1`, no `track_ids` or `query`). Tracks that
   already got TrackChat's memory cues have more than one cue: for hot
   cues on those, pass `max_existing_cues: null` with a `query` (a
   playlist). Settings come from step 2; pass `colours: false` for no
   colours.
4. Optionally show one track first with `get_phrases` (same
   `cue_type`):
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
and `comments` (exact names, for example `["Intro", "Build", "Drop",
"Drop 2", "Breakdown", "Verse", "Chorus", "Bridge", "Outro", "32 bars
left", "16 bars left", "32 bars before Drop"]` for the phrase cues). A name also matches the
older shared names: "Intro end" removes "Drop / Intro end".
`on_hot_cues: true` (FR-118) removes only memory cues within two beats
of one of the track's hot cues: use it when the user doesn't want both on
one spot (with `memory_at_hot_cues: false` saved, new plans won't add
them again). Show every cue listed, ask, then `apply_plan`.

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
