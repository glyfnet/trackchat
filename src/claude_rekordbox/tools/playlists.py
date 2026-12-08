"""`list_playlists`, `get_playlist_tracks`, `list_my_tags` (spec §8.1, FR-14, FR-23)."""

from __future__ import annotations

from claude_rekordbox.core import filter as core_filter
from claude_rekordbox.core.playlists import resolve_playlist
from claude_rekordbox.core.track import IndexedTrack
from claude_rekordbox.errors import ErrorCode, PluginError
from claude_rekordbox.library.reads import my_tag_rows, smart_members
from claude_rekordbox.models.playlist import (
    MyTagEntry,
    MyTagSection,
    MyTagTree,
    PlaylistList,
    PlaylistNode,
)
from claude_rekordbox.models.track import TrackPage
from claude_rekordbox.runtime import Runtime
from claude_rekordbox.tools.search import summary

MAX_PLAYLIST_ROWS = 500


def list_playlists(
    rt: Runtime,
    under_path: str | None = None,
    depth: int | None = None,
    count_smart: bool = False,
    offset: int = 0,
    limit: int = 200,
) -> PlaylistList:
    lib = rt.library(rt.load_config())
    idx = lib.index()
    root = "root"
    if under_path:
        folder = resolve_playlist(under_path, idx.playlists, idx.paths)
        if folder.kind != "folder":
            raise PluginError(ErrorCode.INVALID_INPUT, f"{idx.paths[folder.id]!r} is not a folder")
        root = folder.id

    nodes: list[PlaylistNode] = []
    stack = [(pid, 0) for pid in reversed(idx.children.get(root, []))]
    while stack:
        pid, d = stack.pop()
        pl = idx.playlists[pid]
        count: int | None
        if pl.kind == "playlist":
            count = len(idx.playlist_tracks.get(pid, []))
        elif pl.kind == "folder":
            count = len(idx.children.get(pid, []))
        elif count_smart:
            try:
                count = sum(m in idx.by_id for m in smart_members(lib.db(), pid, pl.name))
            except PluginError:
                count = None  # conditions that cannot be evaluated (e.g. an unknown unit)
        else:
            count = None
        nodes.append(
            PlaylistNode(
                id=pid, name=pl.name, path=idx.paths[pid], kind=pl.kind, depth=d, count=count
            )
        )
        if pl.kind == "folder" and (depth is None or d + 1 < depth):
            stack.extend((c, d + 1) for c in reversed(idx.children.get(pid, [])))

    limit = max(1, min(limit, MAX_PLAYLIST_ROWS))
    return PlaylistList(total=len(nodes), offset=offset, playlists=nodes[offset : offset + limit])


def get_playlist_tracks(
    rt: Runtime, playlist: str, offset: int = 0, limit: int | None = None
) -> TrackPage:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    pl = resolve_playlist(playlist, idx.playlists, idx.paths)
    tracks: list[IndexedTrack]
    if pl.kind == "folder":
        raise PluginError(
            ErrorCode.INVALID_INPUT,
            f"{idx.paths[pl.id]!r} is a folder; use list_playlists(under_path=...) to see inside",
        )
    if pl.kind == "playlist":
        tracks = [idx.by_id[t] for t in idx.playlist_tracks.get(pl.id, [])]
    else:
        members = smart_members(lib.db(), pl.id, pl.name)
        tracks = core_filter.sort_tracks([t for t in idx.tracks if t.id in members], [])
    limit = min(limit or state.config.page_size, state.config.page_size)
    return TrackPage(
        total=len(tracks),
        offset=offset,
        tracks=[summary(t) for t in tracks[offset : offset + limit]],
        query_echo={"playlist": idx.paths[pl.id], "kind": pl.kind, "limit": limit},
    )


def list_my_tags(rt: Runtime) -> MyTagTree:
    lib = rt.library(rt.load_config())
    lib.index()  # schema check
    rows = my_tag_rows(lib.db())
    sections = {r.id: r for r in rows if r.is_section}
    grouped: dict[str, list[MyTagEntry]] = {}
    for r in sorted((r for r in rows if not r.is_section), key=lambda r: (r.seq, r.id)):
        grouped.setdefault(r.parent_id, []).append(
            MyTagEntry(id=r.id, name=r.name, track_count=r.track_count)
        )
    out = [
        MyTagSection(id=s.id, name=s.name, tags=grouped.pop(s.id, []))
        for s in sorted(sections.values(), key=lambda s: (s.seq, s.id))
    ]
    if grouped:  # tags whose section is missing
        orphans = [t for tags in grouped.values() for t in tags]
        out.append(MyTagSection(id="", name="(no section)", tags=orphans))
    return MyTagTree(sections=out)
