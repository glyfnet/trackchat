---
name: find
description: Find tracks in the user's Rekordbox library from a plain-language request, such as "unplayed deep house over 122 BPM I added this year" or "what mixes with track X". Use when the user asks to find, list, show or count tracks in their Rekordbox collection.
argument-hint: <what to find>
---

# Find tracks (FR-60, FR-11, FR-86, FR-87)

Turn the user's request into one `search_tracks` call, show what was
searched for, and show the results. This skill only reads the library.

Tools: `get_library_status`, `search_tracks`, `list_values`, `get_track`,
`list_playlists`, `get_playlist_tracks`, `list_my_tags`,
`find_compatible_tracks` and `order_tracks`.

If these tools aren't available in this chat, don't ask for folder or file
access to Rekordbox: follow the `setup` skill instead.

## Steps

1. If this is the first library call in the conversation, call
   `get_library_status`. If `mode` is `no_library`, tell the user what the
   `hints` say and stop.
2. Build a `TrackQuery` from the request using the mapping below. Put
   only the filters the user asked for; leave everything else unset.
   **Use the library's own spelling.** Before filtering on a genre,
   label, My Tag or comment word you haven't seen in this library, call
   `list_values` with that `field` and a short `contains` (for "minimal",
   `{"field": "genre", "contains": "minimal"}`). Use the values it
   returns; if it only gives `suggestions`, pick the one that clearly
   fits or ask. One `list_values` call per field is enough for the whole
   conversation.
3. Call `search_tracks` with `{"query": {...}}`.
4. Tell the user how the request was read, using `query_echo` in words:
   "Searched for: Deep House, 122+ BPM, never played, added since
   1 Jan 2026". If you had to guess (for example "fast" → 128+ BPM), say
   so.
5. Show the results as a short table: artist, title, BPM, key (Camelot
   and classic), genre, rating. Give the `total`. If there are more than
   shown, say how many and offer the next page (`offset`).
6. Offer to narrow or widen the search, or (when playlist tools are
   available) to make a playlist from the results.

If no tracks match, say which filter is most likely too tight and offer
a looser search. If the text part found nothing, try again once with the
same words in `fuzzy_text` instead of `text`: it forgives typos and
partial names and returns the best matches first, with `scores`. Say that
these are close matches, and mention any result whose score is below 0.7
as a guess. For one specific track, use `get_track` for full detail.
To show what is in a playlist, use `get_playlist_tracks`; to check My Tag
names, use `list_my_tags`.

## Mapping phrases to `TrackQuery`

| The user says | Query |
| --- | --- |
| "deep house", "techno" (a style) | `genre: ["deep house"]` (substring, any case). Check the library's spelling with `list_values` first |
| words that could be a title or an artist | `text: "..."` (every word must appear in title, artist, album or comment) |
| a name that may be misspelled or half remembered ("that Kerri Chandlr track", "something like Rain Danse") | `fuzzy_text: "..."` (ranked, typo-tolerant; results come best first unless you set `sort`) |
| "by Artist X" | `artist: ["x"]` |
| "on label Y" | `label: ["y"]` |
| "around 124" | `bpm_min: 122, bpm_max: 126` (±2) |
| "124 to 128", "between 124 and 128" | `bpm_min: 124, bpm_max: 128` |
| "over 122", "faster than 122" | `bpm_min: 122` |
| "slow", "downtempo" | `bpm_max: 110` (say it is a guess) |
| "fast" | `bpm_min: 128` (say it is a guess) |
| "including half or double time" | `bpm_include_half_double: true` |
| "in A minor", "in 8A" | `keys: ["8A"]` (Camelot or classic both work) |
| "in a key that mixes with 8A" | `compatible_with_key: "8A"` |
| "mixes with <a track>", "what goes after this" | Find the track first, then call `find_compatible_tracks` with its ID (other filters go in `extra`) |
| "what order should I play these" | `order_tracks` with the IDs or the playlist; show each transition and point out the clashes |
| "4 stars or more", "my best" | `rating_min: 4` |
| "unrated" | `rating_max: 0` |
| "coloured red", "the blue ones" (track colour) | `colours: ["Red"]` (Pink, Red, Orange, Yellow, Green, Aqua, Blue, Purple) |
| "tagged Warmup" (My Tag) | `my_tags_any: ["Warmup"]`; "both A and B" → `my_tags_all`; "not B" → `my_tags_none` |
| "in my playlist X" | `in_playlists: ["X"]` (a path `"Folder/Name"` if the name is not unique) |
| "not in any playlist" | `not_in_any_playlist: true` |
| "FLACs", "WAV files" | `formats: ["flac"]` (mp3, mp4, m4a, flac, wav, aiff) |
| "not analysed" | `analysed: false` |
| "unplayed", "never played" | `play_count_max: 0` |
| "played out at my last gig", "played since October" | `played_since: "<date>"` (Rekordbox history; `list_history` gives session dates) |
| "haven't played out since summer", "fresh for this gig" | `not_played_since: "<date>"` |
| "played a lot" | `play_count_min: 10` (say it is a guess) |
| "added this year" | `added_after: "<1 January of the current year>"` |
| "added this month", "recently added" | `added_after:` first day of this month, or 30 days ago for "recently" |
| "added before 2024" | `added_before: "2023-12-31"` |
| "longer than 7 minutes" | `length_min_s: 420` |
| "shortest first", "by BPM" | `sort: [{"key": "length"}]`, `sort: [{"key": "bpm"}]` |
| "newest first" | `sort: [{"key": "added", "order": "desc"}]` |
| "top 10" | `limit: 10` |

Use today's date for relative dates. Dates are `YYYY-MM-DD`.

## Errors

Errors come back as text containing a code, for example
`Error executing tool search_tracks: INVALID_INPUT: unknown key 'H#'`.

- `INVALID_INPUT`: fix the value it names (a key spelling, an unknown My
  Tag: the message lists the known ones) and try again.
- `AMBIGUOUS_PLAYLIST`: the message lists the matching paths. Ask the
  user which one, or pick the one that clearly fits.
- `NOT_FOUND` for a playlist: check the name with `list_playlists`.
- `LIBRARY_NOT_FOUND`: explain the hint from `get_library_status` and stop.
