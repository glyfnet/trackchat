# Requirements: trackchat

Status: **draft for review**. Each requirement has a stable ID that the
spec and every later task refer to. Priority: **M** = must have for v1,
**S** = should have, **C** = could have.
"Backed by" names the library feature it depends on (see
[library-survey.md](library-survey.md)); RBE = rekordbox-edit, PRB = pyrekordbox 0.4.4.

## 1. Functional requirements

### 1.1 Library connection

| ID | P | Requirement | Backed by |
| --- | --- | --- | --- |
| FR-01 | M | Find and open the user's local Rekordbox 6/7 library with no configuration, and allow a path override. | PRB `Rekordbox6Database()` |
| FR-02 | M | Report library status: database path, Rekordbox running yes/no, track count, playlist count, and the time of the last backup. | PRB (`get_rekordbox_pid`) |
| FR-03 | M | Open read-only by default. Write tools are refused unless writes are enabled, and only the user can enable them: in a terminal, or by confirming in a dialog on their computer, outside the chat (D-28). | plugin |

### 1.2 Search and browse

| ID | P | Requirement | Backed by |
| --- | --- | --- | --- |
| FR-10 | M | Search tracks with a structured query: text (title, artist, album, comment), genre, label, BPM range, key (including compatible keys), rating, colour, My Tag, playlist membership, file format, date added, play count, and length. | RBE `search` for the base filters; PRB ORM queries for the rest |
| FR-11 | M | Natural-language search: a skill teaches Claude to turn a request such as "unplayed deep house over 122 BPM I added this year" into an FR-10 query, and to state the query it used. | skill + FR-10 |
| FR-12 | M | Results are small summaries (ID, artist, title, BPM, key, genre, rating, colour, length), paged, with a total count. Never return the whole library. | plugin |
| FR-13 | M | Get full detail for one track, including cues, My Tags, the playlists it is in, and play history. | PRB |
| FR-14 | M | List the playlist tree (folders, playlists, smart playlists) and the tracks in a playlist, in order. | PRB `get_playlist`, `get_playlist_contents` |
| FR-15 | S | Find harmonically compatible tracks for a given track (Camelot ±1 and relative major/minor, within a BPM tolerance). | plugin logic over FR-10 |
| FR-16 | S | Library stats: counts by genre, key, BPM bucket, format, and rating; tracks never played; recently added. | PRB |

### 1.3 Edit track info

| ID | P | Requirement | Backed by |
| --- | --- | --- | --- |
| FR-20 | M | Set a field on one or many tracks: Title, Artist, Album, Composer, Genre, Label, Comment, ISRC, Track No, Disc No, Release Year, Rating. | RBE `edit` |
| FR-21 | M | Find and replace inside a field across many tracks (for example, strip " (Original Mix)"). | RBE `edit` match/replace |
| FR-22 | S | Set track colour, remixer and original artist. | PRB ORM (`ColorID`, `RemixerID`, `OrgArtistID`) |
| FR-23 | S | Add and remove My Tags on tracks, and create My Tags. | PRB ORM (`DjmdMyTag`, `DjmdSongMyTag`; no helper, see Q-03) |
| FR-24 | C | Set musical key by hand. Warn that Rekordbox re-analysis may overwrite it. | PRB ORM (`KeyID`) |
| FR-25 | S | Relink tracks to moved files (folder find and replace) with RBE's missing-file and duration checks. | RBE `edit FolderPath` |

### 1.4 Playlists

| ID | P | Requirement | Backed by |
| --- | --- | --- | --- |
| FR-30 | M | Create a playlist, optionally inside a folder, from a list of track IDs or from a search. | PRB `create_playlist`, `add_to_playlist` |
| FR-31 | M | Add tracks to and remove tracks from a playlist, and reorder tracks. | PRB `add_to_playlist`, `remove_from_playlist`, `move_song_in_playlist` |
| FR-32 | M | Create, rename, move and delete playlists and folders. | PRB `create_playlist_folder`, `rename_playlist`, `move_playlist`, `delete_playlist` |
| FR-33 | S | Create a smart (intelligent) playlist from conditions. | PRB `create_smart_playlist` + `SmartList` |
| FR-34 | S | Order a playlist for a set, either by BPM ramp or by harmonic mixing path. Ordering is a pure, tested function. | plugin |
| FR-35 | C | Duplicate a playlist, and merge playlists without duplicating tracks. | PRB |

### 1.5 Library hygiene

| ID | P | Requirement | Backed by |
| --- | --- | --- | --- |
| FR-40 | M | Find tracks whose audio file is missing on disk. | PRB `FolderPath` + filesystem |
| FR-41 | S | Find likely duplicates (same normalised artist+title, or same file), and show the format, bit rate, and playlists of each copy. | plugin over PRB |
| FR-42 | S | Find tracks with missing tags (no genre, no artist, no BPM or key analysis). | PRB |
| FR-43 | S | Remove tracks from the collection. Deleting the files as well needs a separate, explicit confirmation. | RBE `remove` |
| FR-44 | S | Import files or folders into the collection, optionally into a playlist. | RBE `import_tracks` |
| FR-45 | C | Convert audio formats (for example FLAC to AIFF for older CDJs) and keep cues. Requires FFmpeg. | RBE `convert` |

### 1.6 Safety and undo

| ID | P | Requirement | Backed by |
| --- | --- | --- | --- |
| FR-50 | M | Every write tool has a preview mode and runs in it by default. The preview lists every affected track with its before/after values. | RBE dry run; plugin for direct PRB writes |
| FR-51 | M | Applying a change requires the token from the matching preview, so Claude cannot apply a change the user hasn't seen. A preview token expires if the library changes. | plugin |
| FR-52 | M | Refuse every write while Rekordbox is running, with a clear message. Never bypass these checks. | RBE `RekordboxRunningError`, PRB `commit()` |
| FR-53 | M | Copy master.db (and its WAL/SHM files) and masterPlaylists6.xml to a timestamped backup folder before each applied write batch. For writes that delete or rewrite analysis or artwork files (remove, relink, convert), also back up those files. Keep the last N backups (N is configurable, default 20). | plugin |
| FR-54 | M | Restore the library from a chosen plugin backup (only while Rekordbox is closed). | plugin |
| FR-55 | M | Writes that touch more than a threshold number of tracks (default 50) need explicit confirmation of the count. | plugin |
| FR-56 | S | Keep a local change log (what changed, when, which backup) that the user can list. | plugin |
| FR-57 | — | *Withdrawn 2026-12-09 (spec D-27): TrackChat runs only in the desktop app's chat, which loads no plugin hooks.* The plugin ships a hook that stops Claude's own file tools from changing the plugin config (including `writes_enabled`), the Rekordbox database files, or the plugin's backups. | Claude Code `PreToolUse` hook |

### 1.7 Skills (workflows)

| ID | P | Skill | Purpose |
| --- | --- | --- | --- |
| FR-60 | M | `find` | Natural-language search (FR-11) |
| FR-61 | M | `edit` | Edit track info by conversation, with the preview then apply loop |
| FR-62 | M | `playlist` | Create and manage playlists |
| FR-63 | S | `prep-set` | Build a set: pick tracks by style, length and BPM range, order them (FR-34), and write a playlist |
| FR-64 | S | `clean-tags` | Guided tag cleanup (common junk patterns, casing, missing genres) |
| FR-65 | S | `health-check` | Missing files, duplicates, untagged tracks (FR-40–42) |
| FR-66 | S | `gig-ready` | Check a set before exporting it to USB (FR-80) |
| FR-67 | S | `tracklist` | Match a pasted tracklist; shopping list and playlist (FR-82) |

Skills only explain workflows. Every rule (thresholds, confirmations,
validation) is enforced by the server.

### 1.9 Gigs, history and sharing (v1.1)

| ID | P | Requirement | Backed by |
| --- | --- | --- | --- |
| FR-80 | S | Check a playlist before a gig: files that are missing or won't play on the chosen players (blocking), and lossy files below a bitrate, tracks with no beat grid, cues, key or BPM, and repeated or duplicate tracks (warnings). | plugin, PRB `djmdCue` |
| FR-81 | S | Play history: list history sessions and the tracks played in each, find tracks not played out since a date, and leave recently played tracks out of a search. | PRB `djmdHistory`, `djmdSongHistory` |
| FR-82 | S | Match a pasted tracklist against the library, offline and fuzzily, and say which tracks the user owns and which are missing. | plugin |
| FR-83 | S | Export a playlist as M3U8, CSV or a printable setlist. The server returns the text; it writes no files. | plugin |
| FR-84 | S | Quality audit: lossy copies below a bitrate, and which have a better copy in the library, with a plan to swap the better copy into the playlists. | plugin, PRB |
| FR-86 | S | Find tracks when the user misspells or half-remembers a name: a ranked, typo-tolerant text search, best match first, with a score per track. It never chooses the tracks a change applies to. | plugin |
| FR-87 | S | List the values a field actually holds in the library (genres, artists, labels, My Tags, keys, years, comment words) with track counts, so Claude uses the library's own spelling; suggest close spellings when nothing matches, and optionally keep case variants apart to find near-duplicates. | plugin |
| FR-88 | S | Get a USB stick ready for Pioneer players: check every playlist in a folder at once (the FR-80 rules, each track listed once with the playlists that hold it), add up the audio file sizes against the stick's capacity, and warn about files too big for FAT32. TrackChat never writes to the stick; the user syncs it from Rekordbox. | plugin, filesystem `stat` |
| FR-89 | S | Compare a plugged-in Pioneer USB stick with the library, reading only: which playlists are new, changed or gone, which tracks aren't on the stick, whose tags differ, and which files the stick's database lists but the stick lacks; say whether the stick has OneLibrary. | plugin, stick `export.pdb` |
| FR-95 | S | Find and remove duplicate cue points: two hot cues, or two memory cues, at the same position (within a tolerance) with the same loop length, keeping the lowest hot cue slot or the earliest memory cue; a memory cue on a hot cue counts only when asked. | PRB `djmdCue`, `contentCue` |
| FR-96 | S | Also find duplicate tracks by audio: the same length and file size under different tags. | PRB `FileSize`, `Length` |
| FR-97 | S | Merge duplicate tracks in one previewed plan: the kept copy takes the others' places in playlists, their My Tags, play history and play counts, and the highest rating; then the copies are removed from the collection, their files kept. | PRB, RBE `remove` |
| FR-90 | S | Unpack a zip of new tracks the user has downloaded: show what's inside first, then extract only the audio files into a new folder under the import folder, never overwriting a file and refusing unsafe paths and oversized archives. TrackChat downloads nothing itself (NFR-01). | plugin, `zipfile` |
| FR-91 | S | Add audio files to Apple Music (macOS), skipping files already in it and formats it can't play (FLAC), and say where Music keeps each file, so Rekordbox can import that same file. | Music app via `osascript` (JXA) |
| FR-92 | S | List Apple Music songs that aren't in the Rekordbox collection, matched by file and then by artist, title and length, leaving out videos and tracks with no local file. | Music app via `osascript` (JXA), index |
| FR-93 | S | Tag the tracks an import adds with My Tags in the same plan, so imports can carry the importer's stage name (by convention a My Tag in an "Imported by" section). | RBE `import_tracks`, PRB `DjmdSongMyTag` |
| FR-94 | S | A `new-music` skill: from a zip or from Apple Music to the Rekordbox collection, tagged with the importer's stage name, each step shown before it runs. | plugin |
| FR-98 | S | Slow tools say what they are doing, step by step, in plain words: each step goes to the client as it happens where the client shows progress, and every step is returned with the result so Claude can tell the user what was done (checks, backup, write, log). | MCP progress notifications |
| FR-99 | S | List lossy tracks worth buying again in better quality (below 320 kbps, or every lossy file), the most played, playlisted and highly rated first, each with a phrase to paste into a store's search, and noting a good enough copy already in the library. | DjmdContent FileType, BitRate |
| FR-100 | S | List the library's artists and remixers, by plays, track count, highly rated tracks or newest release, with titles already owned, to choose whose new releases to look for in a store. | DjmdContent |
| FR-101 | S | Sort downloaded audio files into better copies of tracks in the library (same artist, title and length, better quality), other versions, new music by known artists, new music, and files no better than what is there. Reads tags, falling back to the file name. | mutagen |
| FR-102 | S | Point tracks at better files in one plan, keeping each track's playlists, My Tags, cues, history and rating; the old files stay on disk. TrackChat never searches or downloads from a store. | RBE `edit` FolderPath |
| FR-103 | S | Show a track's phrases from Rekordbox's phrase analysis (name, start time, length in bars) with its cues. | ANLZ `PSSI`, `PQTZ` |
| FR-104 | S | Add memory cues from the phrase analysis in one plan: the intro, the end of the intro, the outro and a chosen number of bars before the end, by default only on tracks with at most one cue, never changing hot cues or adding a cue next to an existing memory cue. | `djmdCue`, `contentCue` |
| FR-105 | S | Add the phrase points as hot cues too (pads in time order from A), colour every phrase cue by one scheme on memory and hot cues alike, and replace hot cues on taken pads only on tracks the user names after seeing them. | `djmdCue` `ColorTableIndex`, `Color` |
| FR-106 | S | Remove cues from named tracks in one plan, filtered by type, hot cue pad and comment, after the user has seen every cue to be removed. | `djmdCue`, `contentCue` |
| FR-107 | S | Offer several cue colour schemes taken from well-known DJ conventions, each shown as a table of point and colour with its source, colour cues by the scheme the user picks (a config default when none is named), and recolour TrackChat's earlier cues to a newly chosen scheme on request. | `djmdCue` `ColorTableIndex`, `Color` |
| FR-108 | S | Add cues at the start of each drop, breakdown, chorus and (on request) build-up from the phrase analysis, as memory or hot cues; with more points than eight pads, the hot cues go to the most useful points first. | ANLZ `PSSI`, `djmdCue` |
| FR-109 | M | Write to the library only after the user approves the plan in a window outside the chat that shows the plan's summary, its counts of items added, changed and removed (removals marked), and its first changes; Cancel, no answer or no window writes nothing. | plugin, native dialog |
| FR-110 | S | Put phrase hot cues only on places to jump to (intro, drops, choruses, breakdowns, builds, outro), one per run of phrases, on a fixed pad layout (intro, first drop, last breakdown and outro always on the same pads), with memory cues for every point; on request, move TrackChat's earlier hot cues to that layout without touching the user's own. | `djmdCue` |
| FR-111 | S | Where a section starts on the same beat as the intro end or a countdown point, name the cues there for both (for example "Drop / Intro end") on memory and hot cues alike, so one spot never carries two different names. | `djmdCue` |
| FR-112 | S | Offer hot cue patterns taken from published hot cue guides, each shown as a table of pad and point with its source, and lay out hot cues by the pattern the user picks. | `djmdCue` |
| FR-113 | S | Keep the user's cue settings (hot cue pattern, colour scheme, memory cue coverage, bars before the end, sections, intro end) in config.toml so every chat uses them; save them from chat only with choices the user made, changing nothing else. | config.toml |
| FR-114 | S | Add a memory cue at every phrase change by default, and name each cue for the phrase that starts on its beat; a bar-count point keeps its own name only where no phrase starts. | ANLZ `PSSI`, `djmdCue` |
| FR-115 | S | Add memory cues a configurable number of bars (default 32 and 16) before each hot cue point of the chosen pattern, where no hot or memory cue already marks the spot. | `djmdCue` |
| FR-116 | S | Offer a `groove_bank` hot cue pattern (A Intro, B groove, C first drop, D first breakdown, G last drop, H Outro, free pads filled with the other drops and choruses); let the user put lead-ins before every phrase change instead of only before hot cue points; and let them leave out memory cues where a hot cue is. All three saved in the cue settings. | `djmdCue` |
| FR-117 | S | Colour a memory cue like the hot cue on the same spot, when memory cues have that colour; in the default scheme colour drops and choruses red and the 16-bar countdown point pink. | `djmdCue` |
| FR-118 | S | Remove the memory cues that sit on one of the track's hot cues (within two beats), on the tracks the user names, after a preview. | `djmdCue` |
| FR-119 | S | Let the user set the colour of every cue point (each phrase type, each countdown point, each lead-in) over any colour scheme, one map for memory and hot cues alike, saved for every chat. | `djmdCue` |
| FR-120 | S | Show each colour scheme, and the colours in use, as a picture of an example track's hot and memory cues. | — |
| FR-121 | S | Walk the user through the cue settings one question at a time (pattern, scheme, own colours, memory cues, each of the 8, 16 and 32 bar countdown and lead-in cues on its own, memory cues on hot cues, intro end) and save the answers. | — |
| FR-85 | M | Use TrackChat from the Claude desktop app's chat: one command adds TrackChat to the desktop app's local MCP servers, and another removes it, keeping the rest of the desktop app's config and a copy of the old file. The setup check reports whether it is connected. | desktop app `claude_desktop_config.json` |

### 1.8 Test fixtures

| ID | P | Requirement | Backed by |
| --- | --- | --- | --- |
| FR-70 | M | Developer setup (`make setup`) builds the test database by running `scripts/make_fixture.py`, which reads a small sample from the local library: N tracks (default 50, chosen to cover every file format, key and rating present) plus every row they reference (artist, album, genre, label, key, colour, My Tags, cues, playlists and folders that contain them, history). It writes an **unencrypted** SQLite master.db with the full Rekordbox schema to `tests/fixtures/master.db`. | PRB `Rekordbox6Database()`, schema reflection as in `copy_unlocked` |
| FR-71 | M | The script only reads the source library. It opens a copy, never the live file, and works while Rekordbox is running. | plugin |
| FR-72 | M | The fixture is **never committed**: `tests/fixtures/` is git-ignored, and a check in `make check` fails if any `.db` file is tracked. Test snapshots and other committed test files must not contain fixture data such as track names or paths; tests assert on structure and counts instead. | plugin, git |
| FR-73 | M | Tests open the fixture with `Rekordbox6Database(path=..., unlock=False)`, always working on a temp copy (the same pattern rekordbox-edit uses). The script also writes a manifest (Rekordbox version, schema hash, row counts, seed) that tests check against. | PRB, pytest |
| FR-74 | M | If no fixture exists (no Rekordbox library on the machine, or in CI), integration tests are **skipped with a clear message** and unit tests still run. `make fixture` rebuilds the fixture on demand, and the same seed picks the same tracks. | pytest |

## 2. Non-functional requirements

| ID | Requirement |
| --- | --- |
| NFR-01 | **Local only.** No network calls at runtime. Library data goes no further than the Claude conversation. |
| NFR-02 | **Platforms:** macOS and Windows, Rekordbox 6 and 7, Python 3.11+. |
| NFR-03 | **Performance:** search over a 20,000-track library returns in under 2 s. Server start-up takes under 3 s. |
| NFR-04 | **Small outputs:** tool responses are capped (default 50 rows, about 8 KB) and paged. |
| NFR-05 | **Pinned upstream versions:** exact versions of rekordbox-edit (0.13.3) and pyrekordbox (0.4.4, the version rekordbox-edit pins). All library calls go through one adapter module. |
| NFR-06 | **Testing:** unit tests for pure logic (query building, ordering, key compatibility). Integration tests against the locally built fixture (FR-70–74), never the live library. CI runs unit tests only. `make check` runs lint, type checks and tests, and must pass. |
| NFR-07 | **Typed contracts:** every tool's input and output is a Pydantic model, and the tool reference is generated from those models. |
| NFR-08 | **One writer:** only one write operation at a time, under a lock, through a single shared `Rekordbox6Database` handle (D-01). |
| NFR-09 | **Easy install:** `uv tool install` then `trackchat desktop install` connects the Claude desktop app; the skills come from the plugin. uv fetches Python and every dependency. FFmpeg is needed only for convert. |
| NFR-10 | **Clear failures:** an unknown Rekordbox schema or version puts the server in read-only mode with an explanation. |
| NFR-11 | **Privacy:** logs never contain file paths or track names unless debug logging is turned on. |
| NFR-12 | **Survives updates:** nothing is written inside the installed plugin folder or the package. The package lives in uv's tools folder; config, backups and the change log go in the user data folder, so they also survive an uninstall. |
| NFR-13 | **Errors reach Claude:** every failure the server expects comes back as a tool error with a stable code, never as a generic "Error executing tool". |

## 3. Decisions

| ID | Decision |
| --- | --- |
| D-01 | Use **rekordbox-edit + pyrekordbox only**; rbox is not used. rekordbox-edit handles track edits, import, remove and convert; pyrekordbox handles playlists, smart playlists, My Tags, colour and key. (Was Q-01.) |
| D-02 | **MIT licence** for the plugin; both dependencies are MIT. (Was Q-02.) |
| D-03 | The test database is **built during developer setup** by sampling the local library (FR-70–74). It is **never committed to git**. Because it never leaves the machine, it isn't anonymised. (Was Q-05.) |
| D-04 | No "energy" ordering: set ordering is BPM and harmonic only. (Was Q-07.) |

## 4. Open questions

The spec's decision log tracks these ([specification.md §14](specification.md)).

| ID | Question | Notes |
| --- | --- | --- |
| Q-06 | Distribution: a plugin marketplace repo, or install from GitHub? | |

Settled (see the survey): Q-04, where `DjmdContent.BPM` is BPM × 100, and
Q-03, where the My Tag row shapes were read from rows Rekordbox wrote in the
maintainer's library.
