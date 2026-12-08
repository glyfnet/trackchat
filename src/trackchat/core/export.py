"""Playlist export as M3U8, CSV or a printable setlist (spec §9.7, FR-83). Pure.

The server only returns the text; Claude saves it where the user asks, so
`apply_plan` stays the only tool that writes.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence
from typing import Literal

from trackchat.core.track import IndexedTrack

ExportFormat = Literal["m3u8", "csv", "setlist"]
EXTENSIONS: dict[ExportFormat, str] = {"m3u8": "m3u8", "csv": "csv", "setlist": "txt"}
CSV_COLUMNS = (
    "position",
    "artist",
    "title",
    "bpm",
    "key",
    "key_classic",
    "genre",
    "length",
    "rating",
    "path",
)


def mmss(seconds: int) -> str:
    m, s = divmod(max(0, seconds), 60)
    if m >= 60:
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _bpm(t: IndexedTrack) -> str:
    return f"{t.bpm:g}" if t.bpm else ""


def _name(t: IndexedTrack) -> str:
    return f"{t.artist} - {t.title}" if t.artist else t.title


def m3u8(tracks: Sequence[IndexedTrack]) -> str:
    lines = ["#EXTM3U"]
    for t in tracks:
        # A comma in the display name is fine; a newline would break the file.
        lines.append(f"#EXTINF:{t.length_s},{_name(t)}".replace("\n", " "))
        lines.append(t.path)
    return "\n".join(lines) + "\n"


def to_csv(tracks: Sequence[IndexedTrack], with_paths: bool = True) -> str:
    out = io.StringIO()
    cols = [c for c in CSV_COLUMNS if with_paths or c != "path"]
    w = csv.writer(out, lineterminator="\n")
    w.writerow(cols)
    for pos, t in enumerate(tracks, start=1):
        row = {
            "position": pos,
            "artist": t.artist,
            "title": t.title,
            "bpm": _bpm(t),
            "key": t.key.camelot if t.key else "",
            "key_classic": t.key.classic if t.key else "",
            "genre": t.genre,
            "length": mmss(t.length_s),
            "rating": t.rating,
            "path": t.path,
        }
        w.writerow([row[c] for c in cols])
    return out.getvalue()


def setlist(name: str, tracks: Sequence[IndexedTrack]) -> str:
    total = sum(t.length_s for t in tracks)
    lines = [name, f"{len(tracks)} tracks, {mmss(total)}", ""]
    width = len(str(len(tracks)))
    for pos, t in enumerate(tracks, start=1):
        key = t.key.camelot if t.key else "-"
        bpm = _bpm(t) or "-"
        lines.append(
            f"{pos:>{width}}. {key:<3} {bpm:>6}  {_name(t)}  ({mmss(t.length_s)})".rstrip()
        )
    return "\n".join(lines) + "\n"


def filename(playlist_name: str, fmt: ExportFormat) -> str:
    """A safe file name on macOS and Windows."""
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", playlist_name).strip(" .") or "playlist"
    return f"{stem}.{EXTENSIONS[fmt]}"
