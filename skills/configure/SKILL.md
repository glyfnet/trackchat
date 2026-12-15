---
name: configure
description: Walk the user through TrackChat's cue settings one question at a time (hot cue pad pattern, colour scheme with example pictures, their own colours per phrase, memory cues, the 8, 16 and 32 bar countdown and lead-in cues, memory cues on hot cues) and save the answers for every chat. Use when the user says "configure TrackChat", "set up my cue settings", "change my cue colours", "make builds orange", "turn on the 8 bars left cue", "show me the colour schemes" or "what are my settings?".
argument-hint: <optional: the setting to change, for example "colours">
---

# Configure cue settings (FR-119 to FR-121)

TrackChat keeps the user's cue choices in its config.toml (`[cues]`), so
every chat uses them. This walkthrough asks about each one, shows what it
looks like, and saves only what the user chooses. It never changes the
library: cues change only when the user later plans and applies them (the
`cues` skill).

Tools: `get_cue_settings`, `list_hot_cue_patterns`,
`list_cue_colour_schemes`, `save_cue_settings`, `get_library_status`.

If these tools aren't available in this chat, don't ask for folder or file
access: follow the `setup` skill instead.

## How to ask

One topic at a time, in the order below, each with the current value from
`get_cue_settings` as the default ("keep it" is always an answer). If the
user named one setting ("change my colours"), go straight to that topic
and skip the rest. Never save a choice the user didn't make or agree to.

**Pictures (FR-120):** `list_cue_colour_schemes` returns, for each scheme
and for `in_use` (the colours in use), an `svg`: an example track with its
hot cue pads above the phrases and its memory cues below, each in its
colour, and a legend. Show each `svg` as an image (an SVG artifact, or an
inline image where the chat can show one), with the scheme's `table`
under it as it is. Say the colours are approximate: Rekordbox's own shades
differ a little.

## Topics

1. **Current settings.** Call `get_cue_settings`; show the settings in a
   short list and its `colour_table` as it is. Ask whether to go through
   everything or change one thing.
2. **Hot cue pads.** `list_hot_cue_patterns`: show each pattern's title,
   one line of description, its source and its `table`. Ask which one
   (`hot_cue_pattern`). Say that one layout across the library makes a
   pad mean the same thing on every track.
3. **Colour scheme.** `list_cue_colour_schemes` (with the user's
   `bars_left` and `lead_in_bars`): show each scheme's picture and table,
   and ask which to start from (`colour_scheme`).
4. **Your own colours (FR-119).** Ask whether any point should have
   another colour. The points: Intro, Intro end, Verse, Build, Drop,
   Breakdown, Chorus, Bridge, Outro, each countdown point ("16 bars
   left") and each lead-in ("16 bars before"). The colours: pink, red,
   orange, yellow, green, aqua, blue, purple. One colour per point colours
   memory and hot cues alike. Preview with `list_cue_colour_schemes`
   (`colour_scheme` and `custom_colours`, the changes only) and show the
   `in_use` picture and table; repeat until the user is happy. Point out
   two points sharing a colour if it hides a difference they care about
   (for example a lead-in and the countdown). A point set to "scheme" goes
   back to the scheme's colour.
5. **Memory cues.** `every_phrase` (a cue at every phrase change) or
   `sections` (only the intro, outro and the sections they list:
   verse, build, drop, breakdown, chorus, bridge). Older CDJs reportedly
   show only 10 memory cues per track from a USB stick: mention it.
6. **Countdown to the end.** Ask about each of 32, 16 and 8 bars left on
   its own (yes or no each): `bars_left` is the list of the ones turned on
   (for example `[32, 16, 8]`, `[16]` or `[]`).
7. **Lead-ins.** Ask about each of 32, 16 and 8 bars before on its own:
   `lead_in_bars`. Then whether they go before each hot cue point
   (`lead_in_to: "hot_cues"`) or before every phrase change
   (`"every_phrase"`).
8. **Memory cues on hot cues.** Should a memory cue also go where a hot
   cue is (`memory_at_hot_cues`)? No means one cue per spot: the hot cue.
9. **Intro end.** A cue where the intro ends (`intro_end`, yes or no).
10. **Save.** Sum up the changes in a short list, ask to save, then call
    `save_cue_settings` with **only** the settings that changed. Show the
    result's `colour_table` and say every chat uses these from now on.
11. **Next.** Settings don't change cues already in Rekordbox. Offer the
    `cues` skill: new cues for tracks with none; `recolour: true` with
    `max_existing_cues: null` to bring TrackChat's cues on a playlist to
    the new colours; `redo_hot_cues: true` after a pattern change. If
    `get_library_status` shows writes off, say applying needs them on.
