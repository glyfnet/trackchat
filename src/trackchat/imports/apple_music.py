"""Read and add to the Apple Music library on macOS (spec §9.14, FR-91, FR-92).

Uses JavaScript for Automation through `osascript`, the same route as the
writes dialog: no new dependency. Apple's iTunesLibrary framework needs a
code-signed app (survey, "Apple Music"), which a uv-installed Python isn't.
The first call asks the user to let the desktop app control Music
(System Settings > Privacy & Security > Automation); a cold start of Music
can take a minute or two while it loads its library.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from trackchat.errors import ErrorCode, PluginError

Runner = Callable[..., subprocess.CompletedProcess[str]]
TIMEOUT_S = 300
#: Formats the Music app can't add (it has no FLAC support).
NOT_IN_MUSIC = {".flac"}
NOT_AUTHORISED = "-1743"

READ_SCRIPT = """
const ft = Application("Music").libraryPlaylists[0].fileTracks;
JSON.stringify({
  id: ft.persistentID(), name: ft.name(), artist: ft.artist(), album: ft.album(),
  duration: ft.duration(), kind: ft.kind(),
  location: ft.location().map(l => l ? l.toString() : null),
  added: ft.dateAdded().map(d => d ? d.toISOString() : null)
});
"""

ADD_SCRIPT = """
function run(argv) {
  const m = Application("Music");
  const lib = m.libraryPlaylists[0];
  return JSON.stringify(argv.map(p => {
    try {
      const t = m.add(Path(p), {to: lib});
      const loc = t.location();
      return {path: p, ok: true, id: t.persistentID(), location: loc ? loc.toString() : null};
    } catch (e) {
      return {path: p, ok: false, error: String(e)};
    }
  }));
}
"""


@dataclass(frozen=True)
class MusicTrack:
    id: str  # persistent ID
    title: str
    artist: str
    album: str
    length_s: int
    kind: str  # "MPEG audio file", "MPEG-4 video file", ...
    path: str | None  # None: no local file
    added: str | None  # ISO date-time

    @property
    def is_video(self) -> bool:
        return "video" in self.kind.casefold()


@dataclass(frozen=True)
class Added:
    path: str
    ok: bool
    id: str | None = None
    location: str | None = None  # where Music keeps the file (it may copy it)
    error: str | None = None


def _run(script: str, args: Sequence[str], platform: str, run: Runner) -> Any:
    if platform != "darwin":
        raise PluginError(
            ErrorCode.APPLE_MUSIC_UNAVAILABLE, "Apple Music is only supported on macOS"
        )
    try:
        done = run(
            ["osascript", "-l", "JavaScript", "-e", script, *args],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PluginError(
            ErrorCode.APPLE_MUSIC_UNAVAILABLE,
            f"the Music app didn't answer within {TIMEOUT_S} s. If a dialog is open in "
            "Music or macOS is asking for permission, deal with it and try again",
        ) from exc
    except OSError as exc:
        raise PluginError(ErrorCode.APPLE_MUSIC_UNAVAILABLE, f"can't run osascript: {exc}") from exc
    if done.returncode != 0:
        err = done.stderr.strip()
        if NOT_AUTHORISED in err:
            raise PluginError(
                ErrorCode.APPLE_MUSIC_UNAVAILABLE,
                "macOS didn't allow TrackChat to control the Music app. Turn it on in "
                "System Settings > Privacy & Security > Automation (under Claude), then retry",
            )
        raise PluginError(ErrorCode.APPLE_MUSIC_UNAVAILABLE, f"the Music app failed: {err[:300]}")
    try:
        return json.loads(done.stdout)
    except json.JSONDecodeError as exc:
        raise PluginError(ErrorCode.INTERNAL, "unexpected answer from the Music app") from exc


def read_library(platform: str = sys.platform, run: Runner = subprocess.run) -> list[MusicTrack]:
    """Every file track in the Music library (no streaming-only tracks)."""
    d = _run(READ_SCRIPT, [], platform, run)
    n = len(d["id"])
    return [
        MusicTrack(
            id=d["id"][i],
            title=d["name"][i] or "",
            artist=d["artist"][i] or "",
            album=d["album"][i] or "",
            length_s=round(d["duration"][i] or 0),
            kind=d["kind"][i] or "",
            path=d["location"][i],
            added=d["added"][i],
        )
        for i in range(n)
    ]


def add_files(
    paths: Sequence[str], platform: str = sys.platform, run: Runner = subprocess.run
) -> list[Added]:
    if not paths:
        return []
    rows = _run(ADD_SCRIPT, list(paths), platform, run)
    return [
        Added(
            path=r["path"],
            ok=bool(r["ok"]),
            id=r.get("id"),
            location=r.get("location"),
            error=r.get("error"),
        )
        for r in rows
    ]
