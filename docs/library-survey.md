# Library survey

What the underlying libraries can do, checked against their source on
2026-12-06. The requirements and the spec may only depend on what is listed
here, or on something added to this file once it has been verified.

**Decision (D-01):** the plugin uses **rekordbox-edit** and **pyrekordbox**
only. rbox is not used. rekordbox-edit already depends on pyrekordbox, so
there is a single database layer.

## rekordbox-edit (jviall)

| | |
| --- | --- |
| Version checked | 0.13.3 (pre-1.0; breaking changes likely) |
| Licence | MIT |
| Language | Python ≥ 3.11 |
| Platforms | macOS, Windows |
| Built on | pyrekordbox **0.4.4** (pinned exactly) |
| Other dependencies | ffmpeg-python (FFmpeg is needed for convert), mutagen, pydantic v2, click, rich, filelock |

### Python API

`rekordbox_edit.api` exposes five functions. Each takes a pyrekordbox
`Rekordbox6Database` and a Pydantic request model, and returns a Pydantic
response model:

| Function | Purpose |
| --- | --- |
| `search(db, SearchRequest)` | Filter tracks. Runs unfiltered if no filters are given. |
| `edit(db, EditRequest)` | Set one field on many tracks, either overwriting it or replacing a matched substring |
| `convert(db, ConvertRequest, progress=)` | Re-encode audio (for example FLAC to AIFF) and keep cues and analysis |
| `import_tracks(db, ImportRequest)` | Add files or folders to the collection, optionally into an existing playlist |
| `remove(db, RemoveRequest)` | Delete tracks, optionally deleting the files too |

**Filters** (`FilterArgs`): track ID, title, artist, album and playlist (each
as a case-insensitive substring or a case-sensitive exact match), format
(mp3, mp4, aac, flac, alac, wav, aiff, video, invalid), path, resolved path,
first N and last N. Repeated values of the same filter are OR'd; different
filters are AND'd. `match_all` and `match_any` change this. Write commands
require at least one real filter.

**Fields `edit` can change:** Title, Comment, ArtistName, AlbumName,
ComposerName, Genre, Label, ISRC, TrackNo, DiscNo, ReleaseYear, Rating
(0–5), and FolderPath (which also updates file name, size, format and the
ANLZ path tag, and skips missing files and duration mismatches unless told
otherwise). It does **not** edit musical key; Rekordbox's analysis would
overwrite it.

**Safety built in:** a dry-run mode on every write; writes are refused while
Rekordbox is running (`RekordboxRunningError`); a single-writer file lock;
it writes only the tracks shown in the preview; skipped tracks are returned
with a `SkipReason`.

**What it does not do:** playlist create, rename, delete or reorder; My
Tags; colours; hot cues; BPM; history. For those the plugin calls
pyrekordbox directly.

**Testing approach upstream:** tests copy a committed, unencrypted fixture
`master.db` to a temp folder and open it with
`Rekordbox6Database(path=...)`. We will do the same.

## pyrekordbox (dylanljones)

| | |
| --- | --- |
| Version | **0.4.4** (tag `v0.4.4`, 2025-08-17), pinned to match rekordbox-edit. 0.5.0 exists; don't upgrade until rekordbox-edit does. |
| Licence | MIT |
| Database access | SQLAlchemy ORM over master.db. SQLCipher via `sqlcipher3`. |

### `Rekordbox6Database`

- **Open:** `Rekordbox6Database(path=None, db_dir="", key="", unlock=True)`.
  With no arguments it finds the library and the key itself.
  `unlock=False` opens an **unencrypted** database, which is how test
  fixtures are opened.
- **Read:** `get_content(**filters)`, `search_content(text)`,
  `get_playlist(...)`, `get_playlist_contents(playlist)`,
  `get_playlist_songs`, `get_my_tag`, `get_my_tag_songs`, `get_history`,
  `get_history_songs`, `get_key`, `get_color`, `get_genre`, `get_label`,
  `get_artist`, `get_album`, `get_cue`, plus ANLZ helpers
  (`get_anlz_paths`, `read_anlz_file`). `query(...)` gives raw ORM access.
- **Playlists:** `create_playlist(name, parent, seq, image_path)`,
  `create_playlist_folder`, `create_smart_playlist(name, smart_list,
  parent, seq, image_path)`, `rename_playlist`, `move_playlist`,
  `delete_playlist`, `add_to_playlist(playlist, content, track_no)`,
  `remove_from_playlist`, `move_song_in_playlist`.
- **Smart lists** (`db6/smartlist.py`): `SmartList` + `Condition`, with the
  logical operators ALL and ANY. Operators: equal, not equal, greater, less,
  in range, in last, not in last, contains, not contains, starts with, ends
  with. Properties: artist, album, album artist, original artist, bpm,
  grouping, comments, producer, stock date, date created, counter (play
  count), file name, genre, key, label, mix name, My Tag, rating, date
  released, remixed by, duration, name, year.
- **Adding related rows:** `add_artist`, `add_album`, `add_genre`,
  `add_label`, `add_content(path)`. There is **no My Tag helper**: My Tags
  need `db.add(tables.DjmdMyTag(...))` and `tables.DjmdSongMyTag`, with
  IDs from `generate_unused_id`. TODO: confirm which columns Rekordbox
  needs on these rows.
- **Track columns** (`tables.DjmdContent`) include Title, BPM (Integer),
  Length, Rating, ReleaseYear, Commnt, KeyID, ColorID, RemixerID,
  OrgArtistID, DJPlayCount, StockDate, FolderPath, FileType and BitRate.
- **Commit:** `commit()` raises `RuntimeError` if Rekordbox is running, and
  bumps the USN (update sequence numbers Rekordbox uses for sync).
  `rollback()` is available.
- **Unencrypted copy:** `copy_unlocked(output_file)` copies the entire
  database to a plain SQLite file. It copies everything; it does not
  sample.

## Verified details (source review, 2026-12-06)

Checked against `pyrekordbox` tag `v0.4.4`, `rekordbox-edit` tag `v0.13.3`
(including its `research/` folder, which records measured Rekordbox
behaviour), and the pyrekordbox format docs (`docs/source/formats/db6.md`).
"RBE research" means a write-up under `rekordbox-edit/research/`.

### Opening and process detection

- **The key is built in.** `Rekordbox6Database(unlock=True)` with no `key`
  uses `deobfuscate(BLOB)`, a constant in `db6/database.py`. No
  `download-key` step and no network access are needed. A key passed in
  must start with `402fd`.
- `get_rekordbox_pid()` matches the process name **exactly** against
  `"rekordbox"` (it strips `.exe`). It does **not** match `rekordboxAgent`,
  the background cloud/sync agent.
- Opening while Rekordbox runs only logs a warning. A missing
  `masterPlaylists6.xml` is also only a warning (`playlist_xml = None`).

### Commit and change tracking

- `db.commit(autoinc=True)`: refuses (RuntimeError) if Rekordbox is running,
  stamps USNs, commits the session, and **then** rewrites
  `masterPlaylists6.xml` (plain `open(path, "w")`, not atomic). The DB and the
  XML are two separate writes.
- **pyrekordbox functions that commit internally:**
  `remove_from_playlist` (calls `self.commit()` after the delete, then
  renumbers the remaining rows *after* the commit), and
  `update_content_path` / `update_content_filename` (default
  `commit=True`).
- **Change tracking is process-global.** `RekordboxAgentRegistry` keeps
  `__update_sequence__`, `__update_history__` and `__enabled__` as *class*
  attributes. Every `Base.__setattr__` on any ORM object, from any
  `Rekordbox6Database` instance in the process, appends to the same buffer.
  `clear_buffer()` moves the buffer into `__update_history__`, which is
  never cleared, so in a long-running process it grows without limit and
  keeps ORM objects alive.
- `autoincrement_local_update_count` reads the counter and writes it back,
  which loses updates against a concurrent writer (RBE research
  `database-concurrency/usn-maintenance.md`). That is safe only because
  `commit()` refuses to run while Rekordbox is open.

### rekordbox-edit 0.13.3 write path

- `edit`, `remove`, `import_tracks` and `convert` all take keyword-only
  `dry_run: bool` and `ops: list[...Op] | None`. With `ops=`, RBE skips its
  filter query and re-checks each op, reporting `db_or_fs_changed` for any
  that changed since the preview.
- Every API write goes through `api/_utils.writing()`: it raises
  `RekordboxRunningError` if Rekordbox runs, then holds
  `rekordbox_edit.locking.database_lock(db.db_directory, ...)` (30 s
  timeout). The lock file lives in RBE's own platformdirs folder, keyed by a
  hash of the DB directory. `database_lock` is exported in `__all__`.
- RBE commits with `db.session.commit()`, not `db.commit()`. It stamps USNs
  itself (`stamp_usns`: one atomic `UPDATE agentRegistry … RETURNING`), and
  never touches `masterPlaylists6.xml`.
- **Replaying `ops` re-checks less than it sounds** (contract test, T7):
  `edit(..., ops=)` skips an op as `db_or_fs_changed` only when its row is
  gone or the field handler's validation (file checks for `FolderPath`)
  now fails. It does not compare the field's current value with the
  preview, so an outside change to that value is overwritten.
- `database_lock` is a filelock singleton: re-entrant within one process,
  exclusive across processes. Its folder is the module constant
  `rekordbox_edit.locking._LOCK_DIR`, created at import time.
- `SkipReason` values: `no_change`, `already_target_format`,
  `unsupported_source_format`, `output_file_exists`, `codec_mismatch`,
  `file_not_found`, `length_mismatch`, `unknown_file_type`,
  `already_exists`, `unsupported_file_type`, `unreadable_file`,
  `db_or_fs_changed`.
- `remove` hard-deletes the `DjmdContent` row and every child row keyed by
  `ContentID` (found by reflection, including `contentCue` and
  `contentFile`). It deletes the track's **ANLZ directory and artwork files**
  under `share/`, and collects orphaned artist, album, genre and label rows.
  Key and colour rows are never deleted.
- Relational edits (`ArtistName`, `AlbumName`, `Genre`, `Label`,
  `ComposerName`) get or create the target row and never rename a shared
  row. An artist row is referenced from six foreign keys, which is why
  orphan checks look at all of them.
- `FolderPath` edits and `convert` rewrite the path tag inside the ANLZ
  files on disk.
- `convert` (T18, 2026-12-08): output formats are `mp3, flac, aiff, wav`;
  only FLAC, ALAC, WAV and AIFF sources are convertible (MP3, AAC, MP4 skip
  as `unsupported_source_format`). Its dry run calls `require_ffmpeg()`
  but probes nothing (classification uses DB values). It commits **each
  file in its own transaction**; a failure raises `ConvertAborted` with
  `converted`, `not_attempted` and `failed_path`, earlier files staying
  committed.
- `FolderPath` validation (T16, 2026-12-08): a missing target skips as
  `file_not_found`; a target of exactly the stored `FileSize` is accepted
  without probing; any other target is probed with `ffprobe`
  (`DependencyMissingError` without FFmpeg). `import_tracks` reads tags
  with mutagen only, and resolves `playlist` by case-insensitive name
  among regular playlists, refusing a shared name.
- `FolderPath` to a different file (T37, 2026-12-09, RBE 0.13.3
  `_field_handlers.FolderPathField` and `_utils._sync_audio_columns`; the
  integration test relinks a fixture MP3 to a WAV): a plain replace (no
  `match`) sets the whole path, and `FileNameL`; `OrgFolderPath` follows
  when it equalled the old path. From the ffprobe it rewrites `FileType`,
  `SampleRate`, `BitDepth` (16 for MP3), `BitRate` (0 for FLAC),
  `FileSize` and `Length` (whole seconds). The length gate is 1.0 s and
  applies only when the track has `AnalysisDataPath` or a cue. ANLZ files
  are not regenerated: only their path tag is rewritten (`post_commit`).

### Database values (DjmdContent and lookups)

| Column | Stored as | Source |
| --- | --- | --- |
| `BPM` | BPM × 100 (`13000` = 130.00). `0` = not analysed | RBE research `import-track-row-shape` |
| `Length` | Seconds (int) | RBE `FolderPathField` compares it with ffprobe seconds |
| `Rating` | Stars 0–5 | RBE 0.13.3 `RatingField`. **Confirmed on the maintainer's library** (values 0, 1, 3, 4, 5 only) |
| `StockDate` | `"YYYY-MM-DD"`, the **import date** (Rekordbox's "Date Added") | RBE research |
| `DateCreated` | `"YYYY-MM-DD"`, the file's **birth time** | RBE research |
| `created_at` | Row timestamp, `"YYYY-MM-DD HH:MM:SS.ffffff"` | RBE research evidence |
| `KeyID` | FK to `djmdKey`. `'0'` = no key (never NULL on imported rows) | RBE research |
| `ColorID` | FK to `djmdColor`. `'0'` = no colour | RBE research |
| `DJPlayCount` | VARCHAR, `0` when never played | RBE research |
| `FileType` | `1` mp3 (`0` also documented), **`3` mp4**, `4` m4a, `5` flac, `11` wav, `12` aif/aiff | pyrekordbox `tables.FileType` and format docs. `3` = `.mp4` was seen on the maintainer's library (84 tracks) and isn't in pyrekordbox's enum |
| `Analysed` | `0` before analysis, `105` after a normal analysis | RBE research |
| `djmdKey.ScaleName` | **The notation depends on the library.** RBE research found 25 classic-notation rows (`A Ab Abm Am … Gm`, including both `Abm` and `G#m`). The maintainer's library has 25 **Camelot** rows (`1A`–`12B`) plus a lowercase `3a`, used by one track. Rows have random IDs and NULL `Seq`. Rekordbox evidently creates a key row from whatever spelling a file's tag carries, so the table is not a fixed enumeration | RBE research; maintainer's library (2026-12-07) |
| `djmdColor.Commnt` | 8 rows, IDs `1`–`8`: Pink, Red, Orange, Yellow, Green, Aqua, Blue, Purple (`SortKey` 1–8, `ColorCode` NULL). These match the UI's names | Maintainer's library |
| `djmdProperty.DBVersion` | Database version string; `"6000"` on the maintainer's Rekordbox 7 library | pyrekordbox `tables.DjmdProperty`; maintainer's library |

### Playlists

- `djmdPlaylist.Attribute`: `0` playlist, `1` folder, `4` smart playlist.
- `SPECIAL_PLAYLIST_IDS`: `"100000"` (Cloud Library Sync) and `"200000"`
  (CUE Analysis Playlist). They are not in the XML.
- `add_to_playlist` refuses anything except `Attribute == 0`. It does not
  update the parent playlist's `updated_at` (nor does Rekordbox, per RBE
  research).
- `delete_playlist` on a folder **deletes all descendants** with no prompt.
- `_create_playlist` adds the row to `masterPlaylists6.xml` in memory. Only
  `db.commit()` saves it.
- The XML stores playlists by hex ID (`Id="{int(id):X}"`), not by name.
- `move_playlist(parent=None)` keeps the current parent, so it cannot move
  a playlist to the top level (it looks up the parent with `ID=="root"`
  and `Attribute 1`, which matches nothing). (T9, 2026-12-07)
- `move_song_in_playlist` has two bugs: when the new position equals the
  old one it returns with change tracking still disabled, and it appends
  its `song` argument to the tracker instead of the row it looked up. This
  project renumbers `TrackNo` itself (`writes_prb._renumber`) and calls
  `registry.on_move` once. (T9, 2026-12-07)

- `djmdCue.Kind`: `0` = memory cue, otherwise the hot cue number
  (pyrekordbox format docs). The maintainer's library uses 1, 2, 3, 5–9
  (no 4).

### Smart lists (`db6/smartlist.py`)

- `Condition(property, operator, unit, value_left, value_right)`, a
  dataclass that validates the property and operator in `__post_init__`.
  `IN_RANGE` needs `value_right`. `SmartList.add_condition(prop, operator,
  value_left, value_right="", unit="")`.
- Valid operators per property: strings use `EQUAL, NOT_EQUAL, CONTAINS,
  NOT_CONTAINS, STARTS_WITH, ENDS_WITH`. Numbers (`bpm, counter, rating,
  duration, year`) use `EQUAL, NOT_EQUAL, GREATER, LESS, IN_RANGE`. Dates
  (`stockDate, dateCreated, dateReleased`) add `IN_LAST, NOT_IN_LAST`.
  `myTag` allows only `CONTAINS, NOT_CONTAINS`. `grouping` (= `ColorID`)
  allows only `EQUAL, NOT_EQUAL`.
- Date values are `"%Y-%m-%d"`. Rekordbox writes `IN_LAST` with
  `ValueUnit="month"` (seen on the maintainer's library; other units are
  unverified).
- **`bpm` values are BPM × 100**, and Rekordbox writes `ValueUnit="0"` for
  them, not `""`. Example: `<CONDITION PropertyName="bpm" Operator="5"
  ValueUnit="0" ValueLeft="12000" ValueRight="12100"/>` (120–121 BPM).
  pyrekordbox's `filter_clause` returned 453 matches for it.
- **`filter_clause` crashes on `IN_LAST` / `NOT_IN_LAST`** in pyrekordbox
  0.4.4: it compares `DjmdContent.StockDate.month`, but the date columns
  are strings, so SQLAlchemy raises `AttributeError`. That also breaks
  `get_playlist_contents` for such a smart list. Seen on 3 of the
  maintainer's 61 smart lists (T2, 2026-12-07). Anything that previews or
  lists a smart playlist must catch this and evaluate date conditions
  itself (done in `reads.evaluate_smart`, T13). pyrekordbox's own code
  knows only the units `day` and `month` and raises `ValueError` on any
  other.
- **`myTag` values are the My Tag ID as a *signed* 32-bit integer.** Tag
  `3457673053` is written `ValueLeft="-837294243"` (`id - 2**32` when
  `id >= 2**31`). pyrekordbox converts it back when *reading*
  (`filter_clause`, which matched the 4 tagged tracks), but `add_condition`
  and `to_xml` write the value unchanged, so a writer must convert it
  first. Attribute order inside `<CONDITION>` varies between rows
  Rekordbox wrote, so parsers must not rely on it. `key` matches against `KeyName`
  (ScaleName). `myTag` values are My Tag IDs. `mixName` has no column
  mapping in pyrekordbox.

### My Tags

- `DjmdMyTag`: `ID, Seq, Name, Attribute, ParentID` plus the standard
  StatsFull columns (`UUID, rb_data_status, rb_local_data_status,
  rb_local_deleted, rb_local_synced, usn, rb_local_usn, created_at,
  updated_at`). Rows form a tree. On the maintainer's library,
  **`Attribute` 1 is a section**, whose `ParentID` is the literal string
  `"root"`, and **`Attribute` 0 is a tag** whose `ParentID` is its section's
  ID. IDs are decimal strings of up to 32 bits (for example `4069636125`),
  so new IDs need `generate_unused_id(…, is_28_bit=False)`. `Seq` counts
  from 1 within each parent, and every row has a `UUID`.
- `DjmdSongMyTag` rows that Rekordbox wrote (4 rows, maintainer's library,
  2026-12-07): `ID` is a **uuid4 string**, `UUID` is a separate uuid4,
  `TrackNo` is **NULL**, `usn` is NULL, and `rb_local_usn` is stamped with
  consecutive values ending at the library's `localUpdateCount`, so one USN
  per row.
- `DjmdSongMyTag`: `ID, MyTagID, ContentID, TrackNo` plus StatsFull.
- `db.add()` registers new rows with the change tracker, so `commit()`
  stamps them.

### History (T23, fixture checked 2026-12-08)

- `djmdHistory`: `ID, Seq, Name, Attribute, ParentID, DateCreated` plus
  StatsFull. Rekordbox files sessions in a tree of **year and month
  folders** (`Attribute` 1; IDs like `2026` and `202611`, the year's
  `ParentID` is `"root"`) holding **sessions** (`Attribute` 0).
  `DateCreated` is text, `YYYY-MM-DD HH:MM:SS`.
- `djmdSongHistory`: `ID, HistoryID, ContentID, TrackNo` plus StatsFull;
  `TrackNo` is the play order from 1. The fixture keeps only the rows of
  its sampled tracks, so its numbers have gaps.
- History says what was played in Rekordbox (or imported from a device),
  not where: there is no venue field.

### SQLite behaviour (RBE research `database-concurrency/`)

- `master.db` runs in **WAL** mode. Readers never block writers, and the
  `-wal` and `-shm` files are part of the live state.
- The pysqlite/sqlcipher driver sends no `BEGIN` before a `SELECT`, so reads
  are never a stable snapshot. The SQLAlchemy identity map does return
  *stale* objects for rows already loaded until `expire_all()` is called.
- `busy_timeout` is 5000 ms by default.

### Other packages

- `sqlcipher3-wheels` 0.5.7 has binary wheels for CPython 3.13 on macOS
  arm64.
- `mcp` (Python SDK) latest is **2.3.0**: `mcp.server.MCPServer` (the
  FastMCP-style API) with `@server.tool(annotations=..., structured_output=...)`,
  `run("stdio")`, and `mcp.server.mcpserver.exceptions.ToolError` for
  anticipated failures. Any other exception reaches the model only as
  `Error executing tool <name>`. **A `ToolError`'s text is also prefixed:**
  the result reads `Error executing tool <name>: <our message>`
  (`tools/base.py`, checked in T4), so the stable code follows that prefix
  rather than starting the text. `mcp.Client(server_instance)` connects
  in-process for tests. It requires pydantic ≥ 2.12, which is compatible
  with RBE's `pydantic>=2,<3`.

### Opening a copy changes it

Opening a WAL-mode copy with pyrekordbox and closing it **checkpoints the
WAL into `master.db` and deletes the `-wal` and `-shm` files**. Any code
that keeps a pristine copy (fixtures, backups) must open a second
throwaway copy, never the one it keeps. (Seen 2026-12-07 while building
the fixture.)

### Maintainer's library (checked 2026-12-07)

Opened from a copy with pyrekordbox 0.4.4 (built-in key worked) while
Rekordbox 7 was running: 5,520 track rows (but see "Soft-deleted rows" below:
only 2,721 are live), 3 playlists, 8 folders, 59 smart
playlists, `local_usn` 226438, one `localUpdateCount` registry row. A
later copy the same day added two test smart playlists, "Dance BPM"
(bpm 120–121) and "Deep House Tagged" (myTag), and 4 tracks tagged with
one My Tag (`local_usn` 226649, 61 smart playlists). BPM
values range from 7329 to 18182 (×100 confirmed); 98 tracks have BPM 0, and 3
have no key. No tracks are coloured, and none are streaming tracks. `copy_unlocked` produced a plain SQLite copy that passes
`integrity_check` and opens with `Rekordbox6Database(path, unlock=False)`.

### Soft-deleted rows (T2, 2026-12-07)

RBE research found that `rbe remove` and Rekordbox's own delete
hard-delete a track. The maintainer's library nevertheless has **2,799 of
5,520 `djmdContent` rows with `rb_local_deleted = 1`**, all with
`updated_at` on 2026-10-17/18 (one bulk event, probably a sync or library
reset), plus one tombstoned `djmdPlaylist` row. None of those tracks is in
a playlist, My-Tagged or in history, and 51 share a `FolderPath` with a
live row. **Neither pyrekordbox (`get_content`, `get_playlist`) nor RBE
`search` filters them out**, so their counts include tombstones. Every
plugin read must exclude `rb_local_deleted != 0` rows itself, and plans
must never target them.

### USB sticks and Rekordbox sync (T32, research 2026-12-09)

Not verified on hardware; from AlphaTheta's notices and community
reverse-engineering. TrackChat relies on none of this in code: it is the
reason TrackChat doesn't write sticks (spec D-29), and what the `usb`
skill tells the user.

- A stick exported since late 2025 carries two libraries in
  `PIONEER/rekordbox/`: the older DeviceSQL `export.pdb` (plus
  `exportExt.pdb`) and **OneLibrary** `exportLibrary.db`, an encrypted
  SQLite file. Analysis files are under `PIONEER/USBANLZ/` in folders
  named from a hash of the track's path on the stick; audio under
  `/Contents`. CDJ-3000, XDJ-XZ and older read `export.pdb`; CDJ-3000X,
  XDJ-AZ, OPUS-QUAD and OMNIS-DUO read only OneLibrary
  ([fourfour notes](https://github.com/morizkraemer/fourfour/blob/master/pioneer-usb-writer/reference-code/PIONEER.md),
  which claim a CDJ-3000 test).
- Rekordbox 7.2.11 writes both libraries on export; **7.3.0 syncs both
  automatically** when a stick it knows is plugged in
  ([AlphaTheta notice](https://alphatheta.com/en/information/important-notice-rekordbox-ver-7-3-0-automatically-sync-the-libraries-on-your-usb-storage-devices/)).
  Sync Manager in older versions sends chosen playlists to a stick.
- Open-source writers, checked 2026-12-09: `rekordbox-pdb` (Python, MIT,
  edits `export.pdb` only, no analysis files, tested only in Rekordbox),
  `onelibrary` (Python, MIT, pre-alpha, "not tested on hardware"),
  pyrekordbox PR #231 (closed unmerged), openboxxx (C++, GPLv2, no
  hardware results). None has a player test of a newly written
  OneLibrary, and the OneLibrary key's derivation is disputed.
- FAT32 holds files up to 4 GiB - 1; exFAT and HFS+ have no such limit.

**Checked on the maintainer's stick (T33, 2026-12-10; Rekordbox 7.3,
exFAT, 119 GB).** `PIONEER/rekordbox/` holds `export.pdb` (3.4 MB, 4096-byte
pages, 20 tables), `exportExt.pdb`, `exportLibrary.db` with `-wal`/`-shm`
(the WAL held more than the main file: copy all three) and
`exportSyncCore.db` with `-wal`/`-shm` (new in the 7.3 sync). TrackChat's
reader (`device/pdb.py`) decoded 2,721 tracks for 2,721 files under
`/Contents`, 71 playlist tree rows (8 folders) and 11,340 entries, every
entry pointing at a track and every parent present. Row slots are the low
13 bits of the u32 at page offset 0x18; index pages have bit 0x40 in the
flags byte at 0x1B. Keys are stored as Camelot names (`8A`), ratings 0 to 5,
tempo ×100. Comments matched the library for 97% of tracks.

- **File paths:** 62 of 2,721 `file_path` values matched the stick's file
  names only after Unicode normalisation (NFC) and case folding: macOS
  wrote accents decomposed, and exFAT ignores case. Compare folded, or let
  the file system resolve the path.
- **Playlists on the stick** use the library's own folder paths (a stick
  playlist `Gigs/Friday` for the library's `Gigs/Friday`); 60 of the
  stick's 63 playlists matched a library playlist by path.

### Cues (T35, checked 2026-12-10 on a copy of the maintainer's library)

- Every cue is stored twice: a `djmdCue` row (`ID`, `ContentID`, `InMsec`,
  `OutMsec` -1 for a point, `Kind`, `Color`, `ColorTableIndex`, `Comment`,
  ...) and an entry in the track's single `contentCue` row, whose `Cues`
  column is compact JSON (a list of objects with the same fields) and
  whose `rb_cue_count` is the number of cues. On all 5,418 `contentCue`
  rows the JSON's cue IDs equal the track's `djmdCue` IDs and the count
  matches; `json.dumps(json.loads(x), separators=(",", ":"))` reproduces
  every row byte for byte.
- A track with no cues has no `contentCue` row (4 live tracks). No cue row
  is soft-deleted (`rb_local_deleted` is 0 on all 6,382), and `usn` and
  `rb_local_usn` are NULL: Rekordbox deletes cue rows outright.
- `Kind`: 0 memory cue (none in this library), 1 to 3 and 5 to 9 hot cues
  A to H (no 4). Live tracks: 3,095 cues on 2,717 tracks, every track with
  hot cue A. 7 tracks had a second hot cue at exactly the same `InMsec`
  (B or D on A, same colour). `djmdCue` rows of the 2,799 tombstoned tracks
  remain live, so reads join to live content.
- Community tools read local cues from `djmdCue`; the analysis files' cue
  tags (`PCOB`, `PCO2`) are not updated by database edits and are rewritten
  by Rekordbox on USB export ([djcues](https://github.com/mcroydon/djcues),
  [mixmap](https://github.com/patrick-b6n/mixmap/pull/66)). Not verified in
  Rekordbox's own UI after an edit: open a cleaned track and check its cues.
- **Memory cues** (T38, 2026-12-10: the maintainer set three in Rekordbox
  7; read from a fixture copy): `Kind` 0, `Color` -1, `OutMsec` -1,
  `InMpegFrame`, `InMpegAbs`, `OutFrame`, `OutMpegFrame`, `OutMpegAbs` 0,
  `ColorTableIndex`, `ActiveLoop`, `BeatLoopSize`, `CueMicrosec` NULL,
  `Comment` the text typed (may be empty), `rb_data_status` 0. `InFrame` is
  `InMsec × 150 ÷ 1000` rounded down (264206 → 39630). The JSON entry has
  the keys `ID, ContentID, ContentUUID, InMsec, InFrame, InMpegFrame,
  InMpegAbs, OutMsec, OutFrame, OutMpegFrame, OutMpegAbs, Kind, Color,
  Comment, UUID, created_at, updated_at` (NULL columns left out), with
  timestamps as `2026-12-10T05:14:05.326+00:00` where rows have
  `2026-12-10 05:14:05.326 +00:00`. Rekordbox stamped a new
  `rb_local_usn` on the `contentCue` row and on the track's `djmdContent`
  row.
- **Plain hot cue** (T39, 2026-12-10: the maintainer set hot cue B in
  Rekordbox 7): `Kind` 2, `Color` -1, `ColorTableIndex`, `ActiveLoop`,
  `BeatLoopSize`, `CueMicrosec` and `Comment` NULL; the JSON entry leaves
  all of those out (no `Comment` key). The rest as for a memory cue.
- **Cue colours** (T39, community-reported, not sampled: the maintainer
  chose not to): rekordbox 7 keeps a hot cue's colour in
  `ColorTableIndex` (the 16-colour picker: 1 blue, 5 light blue, 9 cyan, 14
  teal, 18 teal-green, 22 green, 26 lime, 30 olive, 32 yellow, 38 orange, 42
  red, 45 pink, 49 magenta, 56 purple, 60 light purple, 62 periwinkle; 0 or
  NULL none), with `Color` -1 ([migration helper
  #231](https://github.com/fantuz/rekordbox-migration-helper/issues/231));
  a memory cue's in `Color` 0–7 (pink, red, orange, yellow, green, aqua,
  blue, purple) with `ColorTableIndex` 0 ([rbxport
  #656](https://github.com/chrisle/rbxport/pull/656)). The fixture's
  coloured hot cues use 45, 46 and 6 with `ActiveLoop` 0. Check colours in
  Rekordbox after the first apply.
- TrackChat's own phrase memory cues were in the maintainer's live library
  on 2026-12-10 (comments "Intro", "Intro end", "32 bars left", with
  `rb_local_usn` stamped by pyrekordbox's commit) and Rekordbox opened it
  normally afterwards.
- **JSON order:** on all 57 fixture tracks with more than one cue, the
  `contentCue` JSON is in creation order (`created_at`), not by time or
  kind; new cues are appended.
- Applying the cue cleanup to a copy of the library removed the 7 cues,
  left both stores in step and passed `PRAGMA integrity_check`. A merge on
  the copy kept history, My Tags, rating and play counts and passed it too.

### Analysis files (T38, checked 2026-12-10 on the fixture's 265 tracks)

- Each analysed track has `ANLZ0000.DAT` (`AnalysisDataPath`, relative to
  `share/`) and `.EXT` beside it. The `.EXT` files hold `PPTH`, `PWV3`,
  `PCOB`, `PCO2`, `PQT2`, `PWV5`, `PWV4` and `PSSI`; `.DAT` holds the
  `PQTZ` beat grid. pyrekordbox 0.4.4's `AnlzFile.parse_file` raises
  `ConstError` on these `.EXT` files (a tag's constant differs), so
  TrackChat walks the tags itself (spec §6.6).
- Phrases (`PSSI`) were present on 263 of 264 analysed tracks, unmasked in
  the library (masking is for exports). Moods: 244 high, 16 mid, 3 low.
  Every track's first phrase is Intro (299 Intro phrases: some tracks have
  two); 258 have an Outro, starting at 75–98% of the beats (median 95%).
  4 to 41 phrases a track (median 19). `PSSI`'s end beat is within −20 to
  +12 beats of the grid's length (median −4). The first beat is at 0 to
  495 ms (median 49).
- Planning phrase cues on a fixture copy added 1,007 memory cues to 208
  tracks (50 skipped with more than one cue); after applying, both cue
  stores agreed and `PRAGMA integrity_check` passed. Not yet checked in
  Rekordbox's own UI.

### Apple Music (T34, checked 2026-12-10 on the maintainer's Mac)

- **Reading:** no `Library.xml` is shared by default, and Apple's
  iTunesLibrary framework needs a code-signed app with a Music usage key
  ([Apple](https://developer.apple.com/documentation/ituneslibrary)), which
  a uv-installed Python isn't. JXA through `osascript` works: one call
  returned all 2,709 file tracks with ID, name, artist, album, duration,
  kind, location and date added in 1.2 s. The first call after Music
  launched took about 100 s, and the first call at all needed the user to
  allow Automation control of Music.
- **Contents:** 2,486 MPEG, 98 purchased AAC, 55 WAV, 16 AAC, 8 AIFF and 33
  MPEG-4 video tracks; one track had no file.
- **Shared with Rekordbox:** of 2,669 Music audio tracks with a file,
  2,627 are the same file as a Rekordbox track (path compared NFC and
  case-folded) and 42 match only by artist and title (another copy).
- **Adding:** `Music.add(Path(p), {to: libraryPlaylists[0]})` returns the
  new track. With Music's "Copy files to Music Media folder" on, the
  returned location is Music's copy (here on another volume), not the file
  given, so Rekordbox should import that location. A test track added this
  way was deleted again by persistent ID.
- Music can't play FLAC (it imports MP3, AAC, ALAC, WAV and AIFF).

## Implications for this project

1. **One database layer.** Every read and write goes through one
   `Rekordbox6Database` handle, shared by the rekordbox-edit calls and the
   direct pyrekordbox calls.
2. **MIT throughout**, so the plugin can be MIT.
3. **Safety coverage differs.** rekordbox-edit's writes come with
   preview, lock and skip checks. Direct pyrekordbox writes (playlists, My
   Tags, colour, key) do not, so the plugin has to provide its own preview
   and confirmation for them.
4. **Pin exact versions:** rekordbox-edit 0.13.3 and pyrekordbox 0.4.4.
5. **Fixtures:** developer setup samples a small, unencrypted master.db from the
   local library. It is never committed (FR-70–74, D-03).
6. **Atomic PRB plans need care.** `remove_from_playlist` and
   `update_content_*` commit partway through, so the adapter must not call
   them inside a plan that should commit once (spec D-16).
7. **The change tracker is shared process-wide**, so the read handle and the
   write handles affect each other. The adapter clears it before each write
   and trims its history (spec D-17).
8. **Backups must include `share/` files** for plans that touch ANLZ or
   artwork (remove, relink, convert), not just `master.db` (spec D-19).
9. **Restore must handle the WAL files** as part of the database state, or
   a stale `-wal` would be replayed onto the restored file (spec §10.3).
