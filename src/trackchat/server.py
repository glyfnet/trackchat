"""MCP wiring only: registers tools and maps errors (spec §3, D-20).

Stdout belongs to the MCP stdio transport (D-12); nothing here prints.
"""

import asyncio
import functools
import inspect
import logging
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Literal, ParamSpec, TypeVar

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel

from trackchat import __version__, progress
from trackchat.config import LeadInTo, MemoryCues
from trackchat.core.upgrades import ArtistSort, Target
from trackchat.core.values import ValueField, ValueSort
from trackchat.errors import ErrorCode, PluginError
from trackchat.models.export import PlaylistExport
from trackchat.models.gig import GigReadiness
from trackchat.models.health import LibraryCheck, LibraryStats
from trackchat.models.history import HistoryList, HistoryTracks
from trackchat.models.imports import MusicAddResult, MusicComparison, ZipContents, ZipExtracted
from trackchat.models.phrases import (
    ColourSchemes,
    CueSettingsResult,
    HotCuePatterns,
    TrackPhrases,
)
from trackchat.models.plan import ApplyResult, BackupList, ChangeList, Plan
from trackchat.models.playlist import MyTagTree, PlaylistAction, PlaylistList
from trackchat.models.quality import QualityCheck
from trackchat.models.query import TrackQuery
from trackchat.models.status import LibraryStatus
from trackchat.models.track import CompatiblePage, OrderedSet, TrackDetail, TrackPage
from trackchat.models.tracklist import TracklistMatch
from trackchat.models.upgrades import ArtistList, DownloadMatches, UpgradeList, UpgradePair
from trackchat.models.usb import UsbComparison, UsbReadiness
from trackchat.models.values import ValueList
from trackchat.models.writes import WritesResult
from trackchat.runtime import Runtime
from trackchat.tools import (
    cleanup,
    collection,
    edit,
    export,
    gig,
    health,
    history,
    imports,
    my_tags,
    phrase_cues,
    playlist_change,
    playlists,
    quality,
    safety,
    search,
    sets,
    usb,
    values,
    writes,
)
from trackchat.tools import tracklist as tracklist_tool
from trackchat.tools import upgrades as upgrades_tool
from trackchat.tools.phrase_cues import CueType, RemoveType, Section
from trackchat.tools.status import library_status

log = logging.getLogger("trackchat")

P = ParamSpec("P")
M = TypeVar("M", bound=BaseModel)

#: R and P tools (spec §8): they never write.
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
#: apply_plan only (D-20).
WRITES = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
)

#: enable_writes / disable_writes (D-28): they change only config.toml, never the library.
CONFIG = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)

#: extract_zip / add_to_apple_music (D-31): they add files, never touch the Rekordbox library.
FILES = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)

INSTRUCTIONS = (
    "Tools for a local Rekordbox library. Every change is two steps: a plan_* tool returns "
    "a preview and a token, the user confirms, then apply_plan(token) writes it after the "
    "user clicks Apply in a TrackChat window outside the chat. Show the whole plan, and show "
    "it again whenever its scope changes, before apply_plan. "
    "Errors carry a stable code such as REKORDBOX_RUNNING or WRITES_DISABLED. "
    "These tools read the library themselves: never ask the user for folder or file "
    "access to Rekordbox, and never open or copy its database (master.db) directly. "
    "Slow tools return steps, what they did in order: before one, say what comes next; "
    "after, tell the user the steps briefly."
)


def compact_result(model: BaseModel) -> CallToolResult:
    """Structured output in full, plus a compact text copy (spec §8 output size).

    The SDK's default text copy is JSON indented by two spaces, which doubles
    the size of a page of tracks. The text omits null fields; the structured
    content keeps every field and is still validated against the output model.
    """
    text = model.model_dump_json(exclude_none=True)
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=model.model_dump(mode="json"),
    )


#: The keyword the SDK fills with the request's Context; hidden from the input schema.
CONTEXT_ARG = "mcp_context"


def _sender(ctx: Context | None) -> progress.Sender | None:
    if ctx is None:
        return None

    async def send(count: int, message: str) -> None:
        await ctx.report_progress(count, None, message)

    return send


def tool_boundary(fn: Callable[P, Awaitable[M]]) -> Callable[P, Awaitable[CallToolResult]]:
    """Map every exception to a coded ToolError (D-20, NFR-13) and compact the result.

    Without this, the SDK shows the model only "Error executing tool <name>".
    `functools.wraps` keeps the original signature, so the SDK still derives
    the input and output schemas from `fn`. One extra keyword, CONTEXT_ARG,
    asks the SDK for the request Context: each call gets a progress recorder
    whose steps go out as progress notifications and into the result's
    `steps` field when the model has one (D-33).
    """

    @functools.wraps(fn)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> CallToolResult:
        ctx = kwargs.pop(CONTEXT_ARG, None)
        recorder = progress.Progress(
            _sender(ctx if isinstance(ctx, Context) else None), asyncio.get_running_loop()
        )
        token = progress.start(recorder)
        try:
            model = await fn(*args, **kwargs)
        except PluginError as exc:
            log.info("tool %s failed: %s", fn.__name__, exc.code)
            raise ToolError(exc.as_text()) from exc
        except ToolError:
            raise
        except Exception as exc:
            log.exception("tool %s crashed", fn.__name__)
            internal = PluginError(ErrorCode.INTERNAL, f"{type(exc).__name__}: {exc}")
            raise ToolError(internal.as_text()) from exc
        finally:
            progress.stop(token)
            await recorder.flush()
        if recorder.steps and "steps" in type(model).model_fields:
            model = model.model_copy(update={"steps": recorder.steps})
        return compact_result(model)

    sig = inspect.signature(fn)
    extra = inspect.Parameter(
        CONTEXT_ARG, inspect.Parameter.KEYWORD_ONLY, default=None, annotation=Context | None
    )
    wrapper.__signature__ = sig.replace(parameters=[*sig.parameters.values(), extra])  # type: ignore[attr-defined]
    wrapper.__annotations__ = {**fn.__annotations__, CONTEXT_ARG: Context | None}
    return wrapper


def build_server(runtime: Runtime | None = None) -> MCPServer:
    rt = runtime if runtime is not None else Runtime()
    server = MCPServer(name="trackchat", version=__version__, instructions=INSTRUCTIONS)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def get_library_status() -> LibraryStatus:
        """Report the library path, whether Rekordbox is running, whether writes are
        enabled (and how to enable them), and track and playlist counts. Call this first."""
        return await rt.run(library_status, rt)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def search_tracks(query: TrackQuery) -> TrackPage:
        """Search the collection. All set filters must match (AND); values within one list
        field are alternatives (OR). Returns at most page_size tracks plus the total count;
        page with offset. query_echo shows how the query was understood: tell the user."""
        return await rt.run(search.search_tracks, rt, query)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def get_track(track_id: str) -> TrackDetail:
        """Full detail for one track: tags, file, cues, My Tags, playlists and play history."""
        return await rt.run(search.get_track, rt, track_id)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def list_playlists(
        under_path: str | None = None,
        depth: int | None = None,
        count_smart: bool = False,
        offset: int = 0,
        limit: int = 200,
    ) -> PlaylistList:
        """List folders, playlists and smart playlists depth-first with their paths
        ("Folder/Sub/Name"). under_path limits it to one folder; depth=1 shows only the
        first level. count is tracks for a playlist and children for a folder; smart
        playlists are counted only with count_smart=true (slower)."""
        return await rt.run(
            playlists.list_playlists, rt, under_path, depth, count_smart, offset, limit
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def get_playlist_tracks(
        playlist: str, offset: int = 0, limit: int | None = None
    ) -> TrackPage:
        """Tracks in a playlist in their playlist order (a smart playlist's current matches,
        by artist). playlist is a path, a unique name, or an ID from list_playlists."""
        return await rt.run(playlists.get_playlist_tracks, rt, playlist, offset, limit)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def list_my_tags() -> MyTagTree:
        """My Tag sections and their tags, with how many tracks carry each tag."""
        return await rt.run(playlists.list_my_tags, rt)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def list_values(
        field: ValueField,
        contains: str | None = None,
        scope: TrackQuery | None = None,
        sort: ValueSort = "count",
        offset: int = 0,
        limit: int = 100,
        exact_spelling: bool = False,
    ) -> ValueList:
        """The values one field actually holds in this library, with track counts: genres,
        artists, labels, My Tags, keys, years, words used in comments and so on. Call it
        before filtering on a name you are not sure of, to use the library's own spelling
        ("Minimal / Deep Tech", not "minimal"). contains narrows the list; when nothing
        contains it, suggestions lists close spellings. scope narrows it with any
        search_tracks filters. Case and accent variants are merged into the most common
        spelling unless exact_spelling is true, which lists each spelling separately (to
        find near-duplicates such as "Deep House" and "Deep house")."""
        return await rt.run(
            values.list_values, rt, field, contains, scope, sort, offset, limit, exact_spelling
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def get_library_stats(scope: TrackQuery | None = None) -> LibraryStats:
        """Counts by genre (top 30), key, 5-BPM bucket, format and rating, plus total
        length, never-played tracks and tracks added in the last 30 days. scope narrows
        it with any search_tracks filters (limit and offset are ignored)."""
        return await rt.run(health.get_library_stats, rt, scope)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def check_library(
        checks: list[Literal["missing_files", "duplicates", "untagged", "duplicate_cues"]]
        | None = None,
        scope: TrackQuery | None = None,
        strict_duplicates: bool = False,
        offset: int = 0,
        limit: int | None = None,
        cue_tolerance_ms: int = 10,
        include_memory_at_hot_cues: bool = False,
    ) -> LibraryCheck:
        """Find problems: missing_files (the audio file isn't on disk), duplicates (same
        file; same artist and title, where "(Original Mix)" and "(Extended Mix)" are
        ignored unless strict_duplicates; or same_audio: the same length and file size
        under different tags), untagged (no artist, genre, BPM or key, or not analysed)
        and duplicate_cues (two hot cues, or two memory cues, within cue_tolerance_ms of
        each other with the same loop length; include_memory_at_hot_cues also counts a
        memory cue on a hot cue). Default: all four. totals gives the full counts;
        offset and limit page each list separately. scope narrows it with search_tracks
        filters. Fix duplicates with plan_merge_duplicates, cues with
        plan_remove_duplicate_cues."""
        return await rt.run(
            health.check_library,
            rt,
            checks,
            scope,
            strict_duplicates,
            offset,
            limit,
            cue_tolerance_ms,
            include_memory_at_hot_cues,
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def list_history(
        since: date | None = None,
        until: date | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> HistoryList:
        """Rekordbox play history sessions, newest first, with their date and track
        count; since and until (inclusive dates) narrow them. To find tracks played or
        not played out since a date, use search_tracks with played_since or
        not_played_since instead."""
        return await rt.run(history.list_history, rt, since, until, offset, limit)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def get_history_tracks(
        session: str, offset: int = 0, limit: int | None = None
    ) -> HistoryTracks:
        """The tracks played in one history session, in play order. session is an ID
        from list_history, the session's exact name, or a date (YYYY-MM-DD) when only
        one session is on that day."""
        return await rt.run(history.get_history_tracks, rt, session, offset, limit)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def match_tracklist(
        tracklist: str, offset: int = 0, limit: int | None = None
    ) -> TracklistMatch:
        """Match a pasted tracklist (one track per line, up to 500; "Artist - Title",
        with or without numbers, times or [Label]) against the library, offline. Each
        line is owned (score 0.85 or more), maybe (0.6 or more: confirm with the user)
        or missing. owned_track_ids is ready for a playlist create; missing_lines is
        the shopping list. lines pages the details with offset and limit."""
        return await rt.run(tracklist_tool.match_tracklist, rt, tracklist, offset, limit)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def export_playlist(
        playlist: str,
        format: Literal["m3u8", "csv", "setlist"] = "setlist",
        with_paths: bool = True,
    ) -> PlaylistExport:
        """Export a playlist as text: m3u8 (for other players and apps), csv (artist,
        title, BPM, key, genre, length, rating and path; with_paths=false leaves paths
        out for sharing) or setlist (a numbered list with key, BPM and length to print).
        Nothing is written: save content to the file the user asks for, using
        suggested_filename if they give none."""
        return await rt.run(export.export_playlist, rt, playlist, format, with_paths)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def check_quality(
        min_bitrate: int = 320,
        scope: TrackQuery | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> QualityCheck:
        """Find lossy tracks (MP3, AAC) below min_bitrate kbps, and for each any better
        copy in the library: same artist and title, lossless or a higher bitrate, file
        on disk. Tracks with a better copy come first. To use the better copy, plan a
        playlist replace_track action (track_id: the low-bitrate copy, with_track_id:
        the better one). scope narrows the check with search_tracks filters."""
        return await rt.run(quality.check_quality, rt, min_bitrate, scope, offset, limit)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def find_upgrades(
        target: Target = "320",
        scope: TrackQuery | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> UpgradeList:
        """Tracks worth buying again in better quality, for any store (Beatport, a
        record pool): lossy files below 320 kbps (target "320") or every lossy file
        (target "lossless"), the most played, playlisted and highly rated first. Each
        has a search phrase to paste into the store, and better_copy_id when the library
        already has a good enough copy. TrackChat never searches or downloads from a
        store: the user does, then match_downloads finds what they got."""
        return await rt.run(upgrades_tool.find_upgrades, rt, target, scope, offset, limit)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def rank_artists(
        sort: ArtistSort = "plays",
        include_remixers: bool = True,
        min_tracks: int = 1,
        scope: TrackQuery | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> ArtistList:
        """The library's artists (split on commas, feat., vs; remixers included unless
        include_remixers=false), sorted by plays, tracks, rated (4-5 star tracks) or
        newest release year, with titles already owned. Use it to choose artists whose
        new releases to look for in a store; scope narrows it (a genre, a playlist)."""
        return await rt.run(
            upgrades_tool.rank_artists,
            rt,
            sort,
            include_remixers,
            min_tracks,
            scope,
            offset,
            limit,
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def match_downloads(
        paths: list[str], recurse: bool = False, offset: int = 0, limit: int | None = None
    ) -> DownloadMatches:
        """What each downloaded audio file is (files or folders; extract a zip first with
        extract_zip): an upgrade for a track you have (same artist, title and length,
        better quality), same_or_worse, other_version (another mix or edit),
        new_known_artist, new, or unreadable. Reads tags, falling back to the
        "Artist - Title" file name. upgrade_pairs feed plan_upgrade_files; import_paths
        feed plan_import."""
        return await rt.run(upgrades_tool.match_downloads, rt, paths, recurse, offset, limit)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def check_gig_ready(
        playlist: str,
        older_players: bool = False,
        min_bitrate: int = 320,
        offset: int = 0,
        limit: int | None = None,
    ) -> GigReadiness:
        """Check that every track in a playlist will play on the night, before
        exporting it to USB. Blocking: missing_file, unsupported_format and
        sample_rate_too_high. Warnings: low_bitrate (lossy below min_bitrate kbps),
        not_analysed (no beat grid), no_cues, no_key, no_bpm, repeated (listed twice) and
        duplicate (another copy of a track already in the set). older_players: CDJs and
        XDJs older than the CDJ-2000NXS2 and XDJ-1000MK2, which can't play FLAC or ALAC
        and read up to 48 kHz. ready is true when nothing blocks."""
        return await rt.run(
            gig.check_gig_ready, rt, playlist, older_players, min_bitrate, offset, limit
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def check_usb_ready(
        playlist: str,
        usb_capacity_gb: float | None = None,
        older_players: bool = False,
        min_bitrate: int = 320,
        offset: int = 0,
        limit: int | None = None,
    ) -> UsbReadiness:
        """Check everything about to go on a USB stick before Rekordbox syncs it:
        playlist is a folder (every playlist and smart playlist under it) or one
        playlist. Runs the check_gig_ready rules on each playlist, then lists each track
        with a problem once, with the playlists that hold it, blocking first. Also adds
        up the audio file sizes: with usb_capacity_gb (the stick's size as sold, in GB),
        fits says whether they fit with 5% to spare. too_big_for_fat32 warns about files
        over 4 GB, which a FAT32 stick can't hold. TrackChat never writes to the stick:
        the user syncs it from Rekordbox. ready is true when nothing blocks."""
        return await rt.run(
            usb.check_usb_ready,
            rt,
            playlist,
            usb_capacity_gb,
            older_players,
            min_bitrate,
            offset,
            limit,
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def compare_usb(
        stick: str | None = None,
        playlist: str | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> UsbComparison:
        """Compare a plugged-in Pioneer USB stick with the library: what a Rekordbox
        sync would change. stick: the volume name or path (default: the only stick
        plugged in). playlist: the library folder or playlist meant for the stick;
        without it, library playlists are matched to stick playlists by path. Per
        playlist: same, different (to_add, to_remove, order_differs) or
        missing_on_stick; only_on_stick lists stick playlists with no library match.
        Per track: not_on_stick, file_missing (in the stick's database, file gone) or
        stale (tags differ: fields shows library and stick values). Reads the stick's
        export.pdb (what a CDJ-3000 reads) and never writes to the stick;
        has_onelibrary says whether it also has OneLibrary, which the CDJ-3000X needs."""
        return await rt.run(usb.compare_usb, rt, stick, playlist, offset, limit)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def find_compatible_tracks(
        track_id: str,
        bpm_tolerance_pct: float | None = None,
        include_half_double: bool = False,
        extra: TrackQuery | None = None,
    ) -> CompatiblePage:
        """Tracks that mix with one track: a compatible key (same, one step either way
        on the Camelot wheel, or the relative major/minor) and a BPM within the tolerance
        (default from config, 6%). include_half_double also matches half and double
        tempo. extra narrows further with any search_tracks filter (not BPM or key) and
        sets limit, offset and sort. Closest matches come first."""
        return await rt.run(
            sets.find_compatible_tracks, rt, track_id, bpm_tolerance_pct, include_half_double, extra
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def order_tracks(
        track_ids: list[str] | None = None,
        playlist: str | None = None,
        mode: Literal["harmonic", "bpm_ramp"] = "harmonic",
        direction: Literal["up", "down", "peak"] = "up",
        peak_at: float = 0.7,
        start_track_id: str | None = None,
    ) -> OrderedSet:
        """Suggest a play order for up to 200 tracks (track_ids or a playlist); writes
        nothing. harmonic chains compatible keys with small BPM steps, starting at
        start_track_id or the slowest track. bpm_ramp sorts by BPM: up, down, or peak
        (rising to the fastest track at peak_at, a fraction of the set, then falling).
        Returns each transition with its key relation, BPM change and whether it
        clashes. To save the order, plan a playlist create or reorder."""
        return await rt.run(
            sets.order_tracks, rt, track_ids, playlist, mode, direction, peak_at, start_track_id
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_track_edit(
        field: str,
        value: str | None = None,
        match: str | None = None,
        replace: str | None = None,
        track_ids: list[str] | None = None,
        query: TrackQuery | None = None,
    ) -> Plan:
        """Preview a change to one field on many tracks; nothing is written. Fields:
        Title, Comment, ArtistName, AlbumName, ComposerName, Genre, Label, ISRC, TrackNo,
        DiscNo, ReleaseYear, Rating (0-5), Remixer, OriginalArtist, Colour (a colour name,
        or "none") and Key (Camelot or classic, or "none"). Give value to set it, or
        match + replace to replace text inside it (not for Colour or Key). Target tracks
        with track_ids (from search_tracks) or a query (every match, ignoring limit).
        Show the plan to the user, then apply_plan."""
        return await rt.run(
            edit.plan_track_edit, rt, field, value, match, replace, track_ids, query
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_my_tags(
        add: list[str] | None = None,
        remove: list[str] | None = None,
        track_ids: list[str] | None = None,
        query: TrackQuery | None = None,
        create_missing_in: str | None = None,
    ) -> Plan:
        """Preview adding and removing My Tags on tracks; nothing is written. Tags are
        names from list_my_tags, or "Section/Tag" when a name is in two sections. A tag
        to add that doesn't exist is created only if create_missing_in names a section
        (created too if new). Target tracks with track_ids or a query (every match).
        Show the plan to the user, then apply_plan."""
        return await rt.run(
            my_tags.plan_my_tags, rt, add, remove, track_ids, query, create_missing_in
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_playlist_change(action: PlaylistAction) -> Plan:
        """Preview one playlist change; nothing is written. action is one of: create
        (name, parent_path, track_ids), create_folder (name, parent_path), add_tracks
        (playlist, track_ids, position), remove_tracks (playlist, track_ids; the tracks
        stay in the collection), reorder (playlist, ordered_track_ids: every track now
        in it), rename (playlist, new_name), move (playlist, new_parent_path, position),
        delete (playlist, recursive: needed for a folder that is not empty),
        create_smart (name, parent_path, match: all|any, conditions), duplicate (playlist,
        new_name, parent_path), merge (sources, target_name, parent_path; duplicates
        left out) and replace_track (track_id, with_track_id, playlists: default every
        playlist with track_id; puts the other copy at the same position). Playlists
        are given as "Folder/Name" paths, unique names or IDs.
        Show the plan to the user, then apply_plan."""
        return await rt.run(playlist_change.plan_playlist_change, rt, action)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def get_phrases(
        track_id: str,
        bars_left: list[int] | None = None,
        intro_end: bool | None = None,
        cue_type: CueType = "memory",
        sections: list[Section] | None = None,
        colour_scheme: str | None = None,
        hot_cue_pattern: str | None = None,
        memory_cues: MemoryCues | None = None,
        lead_in_bars: list[int] | None = None,
        lead_in_to: LeadInTo | None = None,
        memory_at_hot_cues: bool | None = None,
        custom_colours: dict[str, str] | None = None,
    ) -> TrackPhrases:
        """A track's phrases from Rekordbox's analysis (Intro, Up, Down, Chorus, Verse,
        Bridge, Outro, with start time and length in bars), its cues, the cues
        plan_phrase_cues would add (same arguments; unset ones come from the saved cue
        settings), and pads_taken: hot cues it would put on pads that hold another cue."""
        return await rt.run(
            phrase_cues.get_phrases,
            rt,
            track_id,
            bars_left,
            intro_end,
            cue_type,
            sections,
            colour_scheme,
            hot_cue_pattern,
            memory_cues,
            lead_in_bars,
            lead_in_to,
            memory_at_hot_cues,
            custom_colours,
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def list_cue_colour_schemes(
        bars_left: list[int] | None = None,
        lead_in_bars: list[int] | None = None,
        colour_scheme: str | None = None,
        custom_colours: dict[str, str] | None = None,
        svg: bool = True,
    ) -> ColourSchemes:
        """The cue colour schemes, from well-known DJ conventions: each with its source,
        a Markdown table of point and colour, and svg, a picture of an example track's
        hot cues (above) and memory cues (below) in those colours (show the tables as they
        are and each svg as an image, and let the user pick one); current, the scheme
        used when colour_scheme isn't given; in_use, the scheme (colour_scheme, else the
        saved one) with the custom colours over it: the saved custom_colours with the
        given ones on top, to preview a choice before save_cue_settings. Points for
        custom_colours: Intro, Intro end, Verse, Build, Drop, Breakdown, Chorus, Bridge,
        Outro, "N bars left", "N bars before"; colours pink, red, orange, yellow, green,
        aqua, blue, purple, or "scheme" to go back to the scheme's colour."""
        return await rt.run(
            phrase_cues.list_cue_colour_schemes,
            rt,
            bars_left,
            lead_in_bars,
            colour_scheme,
            custom_colours,
            svg,
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def list_hot_cue_patterns() -> HotCuePatterns:
        """The hot cue patterns, each from a published hot cue guide: which pad holds
        which point (intro, drops, breakdowns, outro...), as a Markdown table to show as it
        is, with its source; and current, the pattern used when hot_cue_pattern isn't
        given. Let the user pick, then offer save_cue_settings."""
        return await rt.run(phrase_cues.list_hot_cue_patterns, rt)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def get_cue_settings() -> CueSettingsResult:
        """The cue settings every chat uses (config.toml [cues]): hot cue pattern, colour
        scheme, memory_cues (every_phrase or sections), bars_left, sections, intro_end,
        lead_in_bars (memory cues that many bars before each hot cue point, or every
        phrase change with lead_in_to every_phrase), memory_at_hot_cues (false: no memory
        cue where a hot cue is), custom_colours (the user's colours over the scheme) and
        colour_table, every point's colour in use, to show as it is."""
        return await rt.run(phrase_cues.get_cue_settings, rt)

    @server.tool(annotations=CONFIG)
    @tool_boundary
    async def save_cue_settings(
        hot_cue_pattern: str | None = None,
        colour_scheme: str | None = None,
        memory_cues: MemoryCues | None = None,
        bars_left: list[int] | None = None,
        sections: list[Section] | None = None,
        intro_end: bool | None = None,
        lead_in_bars: list[int] | None = None,
        lead_in_to: LeadInTo | None = None,
        memory_at_hot_cues: bool | None = None,
        custom_colours: dict[str, str] | None = None,
    ) -> CueSettingsResult:
        """Save the user's cue choices in config.toml [cues] so every chat uses them. Only
        the settings given change. custom_colours are merged into the saved ones (a point
        given as "scheme" goes back to the scheme's colour); they colour memory and hot
        cues alike, over any colour_scheme. bars_left and lead_in_bars turn each count on
        (for example [32, 16, 8]; [] for none). It never changes the library, writes or
        any other setting. Call only with choices the user made or agreed to."""
        return await rt.run(
            phrase_cues.save_cue_settings,
            rt,
            hot_cue_pattern,
            colour_scheme,
            memory_cues,
            bars_left,
            sections,
            intro_end,
            lead_in_bars,
            lead_in_to,
            memory_at_hot_cues,
            custom_colours,
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_phrase_cues(
        track_ids: list[str] | None = None,
        query: TrackQuery | None = None,
        max_existing_cues: int | None = 1,
        bars_left: list[int] | None = None,
        intro_end: bool | None = None,
        cue_type: CueType = "memory",
        colours: bool = True,
        replace_hot_cues_on: list[str] | None = None,
        sections: list[Section] | None = None,
        colour_scheme: str | None = None,
        recolour: bool = False,
        redo_hot_cues: bool = False,
        hot_cue_pattern: str | None = None,
        memory_cues: MemoryCues | None = None,
        lead_in_bars: list[int] | None = None,
        lead_in_to: LeadInTo | None = None,
        memory_at_hot_cues: bool | None = None,
        custom_colours: dict[str, str] | None = None,
    ) -> Plan:
        """Preview adding cues from Rekordbox's phrase analysis. Unset arguments come
        from the saved cue settings (get_cue_settings). Memory cues: memory_cues
        every_phrase (a cue at every phrase change) or sections (the Intro, Intro end and
        Outro plus the sections listed), plus bars_left bars before the end, plus
        lead_in_bars bars before each hot cue point of the pattern, or before every
        phrase change with lead_in_to every_phrase (default 32 and 16; [] for none),
        where no hot or memory cue is already. memory_at_hot_cues=false leaves out memory
        cues where a hot cue is or will be. custom_colours go over the scheme's colours
        for this plan (see list_cue_colour_schemes). Each cue is
        named for the phrase that starts there (Drop for a Chorus of a high-mood track,
        Chorus otherwise, Breakdown for Down, Build for Up, Verse, Bridge); a bar point on
        a phrase start takes the phrase's name. Hot cues: on the pads of hot_cue_pattern
        (list_hot_cue_patterns). Coloured by colour_scheme (list_cue_colour_schemes), or
        colours=false for none; uncoloured TrackChat cues get coloured too, and with
        recolour=true coloured ones are changed to the scheme. redo_hot_cues=true removes
        TrackChat-named hot cues not in the pattern and lays them out again. Only tracks
        with at most max_existing_cues cues (default 1; null: any); no tracks or query
        means the whole collection. A hot cue pad that holds another cue is skipped and
        listed in the warnings: ask the user track by track, then plan again with those
        track IDs in replace_hot_cues_on. Show the plan, then apply_plan."""
        return await rt.run(
            phrase_cues.plan_phrase_cues,
            rt,
            track_ids,
            query,
            max_existing_cues,
            bars_left,
            intro_end,
            cue_type,
            colours,
            replace_hot_cues_on,
            sections,
            colour_scheme,
            recolour,
            redo_hot_cues,
            hot_cue_pattern,
            memory_cues,
            lead_in_bars,
            lead_in_to,
            memory_at_hot_cues,
            custom_colours,
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_remove_cues(
        track_ids: list[str] | None = None,
        query: TrackQuery | None = None,
        cue_type: RemoveType = "any",
        pads: list[str] | None = None,
        comments: list[str] | None = None,
        on_hot_cues: bool = False,
    ) -> Plan:
        """Preview deleting cues from the given tracks (track_ids or query; required).
        Every filter given must match: cue_type hot, memory or any; pads (hot cue letters A
        to H); comments (exact, any case: for example the phrase cue names); on_hot_cues
        (only memory cues within two beats of one of the track's hot cues). Only after the
        user asks for it; show the cues listed, then apply_plan."""
        return await rt.run(
            phrase_cues.plan_remove_cues,
            rt,
            track_ids,
            query,
            cue_type,
            pads,
            comments,
            on_hot_cues,
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_relink(
        match: str,
        replace: str,
        track_ids: list[str] | None = None,
        query: TrackQuery | None = None,
        allow_missing: bool = False,
        allow_mismatch: bool = False,
    ) -> Plan:
        """Preview pointing tracks at moved files: replace match with replace in their
        file paths, for example an old drive or folder name. Tracks whose new file is
        missing, or a different length while the track has cues, are skipped unless
        allow_missing or allow_mismatch. Show the plan to the user, then apply_plan."""
        return await rt.run(
            collection.plan_relink,
            rt,
            match,
            replace,
            track_ids,
            query,
            allow_missing,
            allow_mismatch,
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_upgrade_files(
        pairs: list[UpgradePair], allow_length_change: bool = False
    ) -> Plan:
        """Preview pointing tracks at better files (pairs from match_downloads). Each
        track keeps its playlists, My Tags, cues, history and rating; its format,
        bitrate and size are read from the new file. A file of a different length is
        skipped when the track has cues unless allow_length_change. Needs FFmpeg. The
        old files stay on disk. Show the plan to the user, then apply_plan."""
        return await rt.run(upgrades_tool.plan_upgrade_files, rt, pairs, allow_length_change)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_remove_tracks(track_ids: list[str], delete_files: bool = False) -> Plan:
        """Preview removing tracks from the collection (with their cues, history,
        playlist entries and My Tags). delete_files also deletes the audio files, which
        the backup cannot restore; applying that needs confirm_delete_files=true after
        the user explicitly agrees. Show the plan to the user, then apply_plan."""
        return await rt.run(collection.plan_remove_tracks, rt, track_ids, delete_files)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_import(
        paths: list[str],
        recurse: bool = False,
        playlist: str | None = None,
        my_tags: list[str] | None = None,
        create_missing_in: str | None = None,
    ) -> Plan:
        """Preview adding audio files or folders to the collection, optionally into a
        regular playlist. Folders need recurse=true after the user agrees to import
        everything inside. Files already in the collection are skipped. my_tags: My
        Tags for each new track, such as the importer's stage name (by "Section/Tag" or
        a unique name); an unknown tag needs create_missing_in with a section name, such
        as "Imported by". Show the plan, then apply_plan."""
        return await rt.run(
            collection.plan_import, rt, paths, recurse, playlist, my_tags, create_missing_in
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def inspect_zip(path: str) -> ZipContents:
        """List what's in a downloaded zip of tracks before extracting it: audio files
        (extracted), other files such as artwork (left in the zip) and unsafe paths
        (refused), and the new folder extract_zip would create under the import folder.
        Reads only. path is the zip's full path, such as ~/Downloads/Album.zip."""
        return await rt.run(imports.inspect_zip, rt, path)

    @server.tool(annotations=FILES)
    @tool_boundary
    async def extract_zip(path: str) -> ZipExtracted:
        """Extract the audio files of a zip into a new folder under the import folder
        (config import_folder, default ~/Music/TrackChat Imports). Never overwrites
        anything. Needs writes on. Call inspect_zip first and get the user's go-ahead.
        Then add_to_apple_music, or plan_import the files directly."""
        return await rt.run(imports.extract_zip, rt, path)

    @server.tool(annotations=FILES)
    @tool_boundary
    async def add_to_apple_music(paths: list[str]) -> MusicAddResult:
        """Add audio files to the Apple Music library (macOS; up to 200). Files already
        in Music and formats Music can't play (FLAC) are skipped. import_paths gives
        where Music keeps each file (it may copy files into its own folder): import
        those into Rekordbox with plan_import, so both apps share one file. Needs writes
        on and the user's go-ahead. The first use may show a macOS prompt to let Claude
        control Music; a cold start of Music can take a minute or two."""
        return await rt.run(imports.add_to_apple_music, rt, paths)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def compare_apple_music(
        added_since: str | None = None,
        contains: str | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> MusicComparison:
        """Apple Music songs (macOS) that aren't in the Rekordbox collection, newest
        first, with import_paths ready for plan_import. Matched by file, then by
        artist, title and length (other_copy: Rekordbox has another copy). Videos and
        tracks with no local file are counted but not listed. added_since: an ISO date
        (YYYY-MM-DD); contains: text in artist, title or album. Opens the Music app."""
        return await rt.run(imports.compare_apple_music, rt, added_since, contains, offset, limit)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_remove_duplicate_cues(
        track_ids: list[str] | None = None,
        query: TrackQuery | None = None,
        tolerance_ms: int = 10,
        include_memory_at_hot_cues: bool = False,
    ) -> Plan:
        """Preview removing duplicate cue points: a hot cue at the same position (within
        tolerance_ms) as another hot cue, or a memory cue at another memory cue's, with
        the same loop length. The lowest hot cue slot (A first) or the earliest memory
        cue is kept. include_memory_at_hot_cues also removes memory cues sitting on a hot
        cue. Without track_ids or query, checks the whole library. Show the plan, then
        apply_plan."""
        return await rt.run(
            cleanup.plan_remove_duplicate_cues,
            rt,
            track_ids,
            query,
            tolerance_ms,
            include_memory_at_hot_cues,
        )

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_merge_duplicates(keep_track_id: str, remove_track_ids: list[str]) -> Plan:
        """Preview merging duplicate copies of a track into the one to keep: the kept
        track takes each copy's place in regular playlists, gains their My Tags, play
        history and play counts, and the highest rating; then the copies are removed
        from the collection (their files stay on disk). Find groups with check_library
        (duplicates) and let the user choose which copy to keep. Show the plan, then
        apply_plan."""
        return await rt.run(cleanup.plan_merge_duplicates, rt, keep_track_id, remove_track_ids)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_convert(
        format_out: Literal["aiff", "wav", "flac", "mp3"],
        track_ids: list[str] | None = None,
        query: TrackQuery | None = None,
        delete_originals: Literal["none", "lossless", "all"] = "none",
    ) -> Plan:
        """Preview re-encoding tracks to another format (for example FLAC to AIFF for
        older CDJs), keeping cues and analysis. Needs FFmpeg. New files go next to the
        originals; delete_originals other than none deletes the old files and needs
        confirm_delete_files=true when applying. Show the plan, then apply_plan."""
        return await rt.run(
            collection.plan_convert, rt, format_out, track_ids, query, delete_originals
        )

    @server.tool(annotations=CONFIG)
    @tool_boundary
    async def enable_writes() -> WritesResult:
        """Ask the user to allow changes to their Rekordbox library. A dialog opens on their
        computer, outside this chat, and only their click turns writes on: you can't answer
        it. Call this only when the user asks to turn on writes, or agrees to when a change
        fails with WRITES_DISABLED. Tell them to look for the TrackChat dialog first. If they
        cancel, don't call it again unless they ask."""
        return await rt.run(writes.enable_writes, rt)

    @server.tool(annotations=CONFIG)
    @tool_boundary
    async def disable_writes() -> WritesResult:
        """Turn off changes to the Rekordbox library straight away (no dialog). Searching,
        checks and previews keep working."""
        return await rt.run(writes.disable_writes, rt)

    @server.tool(annotations=WRITES)
    @tool_boundary
    async def apply_plan(
        token: str, confirm_count: int | None = None, confirm_delete_files: bool = False
    ) -> ApplyResult:
        """Write a previewed plan to the library. Only call this after showing the plan to
        the user and getting their go-ahead. It opens a TrackChat window on the user's
        computer with the plan's counts and first changes, and writes only when they click
        Apply there; tell them to look for it. Cancel or no answer fails with
        CONFIRMATION_REQUIRED and nothing is written. Takes a backup first. confirm_count must equal
        the plan's affected_count when needs_count_confirmation is true; pass it only when
        the user stated or clearly agreed to that number."""
        return await rt.run(safety.apply_plan, rt, token, confirm_count, confirm_delete_files)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def plan_restore(backup_id: str) -> Plan:
        """Preview restoring the whole library from one of this plugin's backups
        (list_backups). Apply with apply_plan; the current state is backed up first."""
        return await rt.run(safety.plan_restore, rt, backup_id)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def list_backups() -> BackupList:
        """This plugin's library backups, newest first."""
        return await rt.run(safety.list_backups, rt)

    @server.tool(annotations=READ_ONLY)
    @tool_boundary
    async def list_changes(offset: int = 0, limit: int = 50) -> ChangeList:
        """Changes this plugin has applied, newest first, with the backup taken before each."""
        return await rt.run(safety.list_changes, rt, offset, limit)

    return server
