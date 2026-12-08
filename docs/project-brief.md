# Project brief: claude-rekordbox

## Problem

Getting a Rekordbox library ready for a gig is slow, repetitive work.
Typical jobs are fixing messy tags ("(Original Mix)", typos, missing
genres), finding the right tracks for a set ("dark minimal around 124 BPM
in A minor that I haven't played in a while"), building and ordering
playlists, and tidying files that are missing or in the wrong format.
Rekordbox's own UI handles this one track or one filter at a time.
rekordbox-edit and pyrekordbox can make these changes safely in bulk, but only
from the command line or from code.

## Goal

A Claude Code plugin that lets a DJ do library prep by talking to Claude,
with library-level safety: dry runs before any change, backups, and no
writes while Rekordbox is open.

## Users

- **Primary:** a working DJ on macOS or Windows with a local Rekordbox 6/7
  library (often 5,000–20,000+ tracks), who is comfortable installing a
  Claude Code plugin but does not want to write scripts.
- **Secondary:** technical DJs who want a scriptable, reviewable layer
  over their library.

## Solution outline

- A **Claude Code plugin** that contains:
  - a **local MCP server** in Python (both libraries are Python-first),
    built on rekordbox-edit and pyrekordbox (decision D-01) and run over stdio on the user's machine. It exposes small, typed tools
    such as `search_tracks`, `edit_tracks`, `create_playlist` and
    `add_to_playlist`.
  - **skills** for whole workflows, such as `/rekordbox:prep-set`,
    `/rekordbox:clean-tags` and `/rekordbox:find`.
- **Natural-language search:** Claude turns the request into a structured
  query (BPM range, key, genre, rating, colour, My Tag, date added, play
  count, playlist and text). The server runs that query against the
  library. No embeddings and no cloud service: the library never leaves
  the machine.
- **Changes are planned, then applied:** every write tool returns a preview
  first. Claude shows the preview, the user confirms, and then the change
  is applied with a backup taken just before.

## In scope (v1)

Search, metadata editing, playlist management (regular, folders, smart),
My Tags, finding duplicates and missing files, library stats, backup and
restore, and import of new tracks.

## Out of scope (v1)

- Audio analysis, BPM or key detection, waveform generation
- Streaming-service tracks (Beatport, SoundCloud, Tidal)
- USB/SD exports (One Library / Device Library)
- Pro DJ Link and live performance features
- Linux (rekordbox-edit supports macOS and Windows only, and Rekordbox
  has no Linux version)
- Any hosted or cloud service

## Success measures

- A DJ can go from "build me a 90-minute warm-up set" to a correctly
  ordered playlist in Rekordbox in under 5 minutes, without touching the
  Rekordbox UI.
- No write ever happens without a preview the user has seen, or without
  a backup taken first.
- No data loss or corruption on the maintainer's own library during
  testing (checked by reopening it in Rekordbox).

## Constraints

- Both libraries are pre-1.0 and reverse-engineer an undocumented,
  encrypted format. Pin their versions, and test against fixture databases
  rather than a real library.
- Rekordbox must be closed for any write.
- Licensing: the plugin is MIT, the same as both dependencies (D-02).
- Integration tests run against a small fixture built during developer
  setup by sampling the local library (D-03). It is never committed.

## Risks

| Risk | Mitigation |
| --- | --- |
| Library corruption | Back up before every write; dry run by default; refuse writes while Rekordbox runs; write through one database layer at a time |
| A Rekordbox update changes the schema | Check the Rekordbox/DB version on start; fail closed (read-only) when the version is unknown |
| Claude misreads a vague request and edits the wrong tracks | Previews show exact track lists and before/after values; bulk-write thresholds need an explicit "yes" |
| Upstream API churn | Pin rekordbox-edit 0.13.3 / pyrekordbox 0.4.4; keep library calls behind an adapter layer; run contract tests against the fixture |

## Phases

1. **Project and requirements** (this document and [requirements.md](requirements.md))
2. **Specification:** architecture, tool contracts, data model, test strategy, decision log
3. **Build:** read-only tools, then metadata edits, then playlists, then workflow skills
4. **Release:** package the plugin and write install docs
