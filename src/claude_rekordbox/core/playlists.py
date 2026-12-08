"""Resolve playlist references ("Folder/Name", a unique name, or an ID). Pure."""

from __future__ import annotations

from claude_rekordbox.core.track import PlaylistInfo, normalise
from claude_rekordbox.errors import ErrorCode, PluginError


def resolve_playlist(
    ref: str, playlists: dict[str, PlaylistInfo], paths: dict[str, str]
) -> PlaylistInfo:
    """Find one playlist or folder by path, unique name, or ID (spec §7.1 `in_playlists`)."""
    ref = ref.strip().strip("/")
    if ref in playlists:
        return playlists[ref]
    exact = [pid for pid, p in paths.items() if p == ref]
    if len(exact) == 1:
        return playlists[exact[0]]
    want = normalise(ref)
    if "/" in ref:
        hits = [pid for pid, p in paths.items() if normalise(p) == want]
    else:
        hits = [pid for pid, pl in playlists.items() if normalise(pl.name) == want]
    if not hits:
        raise PluginError(
            ErrorCode.NOT_FOUND,
            f"no playlist or folder {ref!r}; call list_playlists to see the paths",
        )
    if len(hits) > 1:
        listed = sorted(paths[h] for h in hits)
        raise PluginError(
            ErrorCode.AMBIGUOUS_PLAYLIST,
            f"{ref!r} matches {len(hits)} playlists; use a full path: " + " | ".join(listed[:20]),
        )
    return playlists[hits[0]]


def descendants(pid: str, children: dict[str, list[str]]) -> list[str]:
    """Every playlist below a folder, depth first, in Rekordbox order."""
    out: list[str] = []
    stack = list(reversed(children.get(pid, [])))
    seen: set[str] = set()
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        out.append(cur)
        stack.extend(reversed(children.get(cur, [])))
    return out
