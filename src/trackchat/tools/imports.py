"""Zip and Apple Music tools (spec §8.5, §9.13, §9.14, FR-90 to FR-92, D-31).

`inspect_zip` and `compare_apple_music` only read. `extract_zip` writes new
files into a new folder and `add_to_apple_music` adds files to the Music
library; neither touches the Rekordbox library, and both need writes on, like
every change TrackChat makes (FR-03).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from trackchat.config import ConfigState
from trackchat.core import apple_match
from trackchat.core.usb_compare import fold
from trackchat.errors import ErrorCode, PluginError
from trackchat.imports import apple_music, zips
from trackchat.models.imports import (
    MusicAdd,
    MusicAddResult,
    MusicComparison,
    MusicTrackInfo,
    ZipContents,
    ZipEntry,
    ZipExtracted,
)
from trackchat.progress import human_size, step
from trackchat.runtime import Runtime

MAX_ENTRIES = 200
MAX_ADD = 200
DEFAULT_IMPORT_FOLDER = Path("~/Music/TrackChat Imports")


def import_folder(state: ConfigState) -> Path:
    raw = state.config.import_folder
    return (Path(raw) if raw else DEFAULT_IMPORT_FOLDER).expanduser()


def _need_writes(state: ConfigState) -> None:
    if not state.writes_enabled:
        why = f" ({state.problem})" if state.problem else ""
        raise PluginError(
            ErrorCode.WRITES_DISABLED,
            f"writes are off{why}. Ask the user whether to turn them on: enable_writes asks "
            "them in a dialog on their computer, or they can run `trackchat writes on`",
        )


def _read_music() -> list[apple_music.MusicTrack]:
    step("Reading the Apple Music library (the first read after Music starts can take a minute)")
    return apple_music.read_library()


def _zip(path: str) -> Path:
    p = Path(path).expanduser()
    if not p.is_file():
        raise PluginError(ErrorCode.NOT_FOUND, f"no such file: {path}")
    if p.suffix.lower() != ".zip":
        raise PluginError(ErrorCode.INVALID_INPUT, f"{p.name} is not a .zip file")
    return p


def inspect_zip(rt: Runtime, path: str) -> ZipContents:
    state = rt.load_config()
    p = _zip(path)
    try:
        items = zips.members(p)
    except zips.ZipProblem as exc:
        raise PluginError(ErrorCode.INVALID_INPUT, str(exc)) from exc
    kinds = Counter(m.kind for m in items)
    order = {"audio": 0, "other": 1, "unsafe_path": 2}
    shown = sorted(items, key=lambda m: (order[m.kind], m.name.casefold()))[:MAX_ENTRIES]
    return ZipContents(
        zip_path=str(p),
        audio_count=kinds["audio"],
        audio_bytes=sum(m.size for m in items if m.kind == "audio"),
        other_count=kinds["other"],
        unsafe_count=kinds["unsafe_path"],
        target_folder=str(zips.target_folder(import_folder(state), p)),
        entries=[ZipEntry(name=m.name, size=m.size, kind=m.kind) for m in shown],
    )


def extract_zip(rt: Runtime, path: str) -> ZipExtracted:
    state = rt.load_config()
    _need_writes(state)
    p = _zip(path)
    folder = zips.target_folder(import_folder(state), p)
    try:
        items = zips.members(p)
        audio = [m for m in items if m.kind == "audio"]
        step(
            f"Extracting {len(audio)} audio files ({human_size(sum(m.size for m in audio))}) "
            f"from {p.name} into {folder}"
        )
        written = zips.extract_audio(p, folder)
    except zips.ZipProblem as exc:
        raise PluginError(ErrorCode.INVALID_INPUT, str(exc)) from exc
    except OSError as exc:
        raise PluginError(ErrorCode.WRITE_FAILED, f"extracting to {folder} failed: {exc}") from exc
    skipped = len(items) - len(written)
    left = f"; left {skipped} other files in the zip" if skipped else ""
    step(f"Extracted {len(written)} files{left}")
    return ZipExtracted(
        folder=str(folder),
        files=[str(w) for w in written],
        not_extracted=sum(m.kind != "audio" for m in items),
    )


def add_to_apple_music(rt: Runtime, paths: list[str]) -> MusicAddResult:
    state = rt.load_config()
    _need_writes(state)
    if not paths:
        raise PluginError(ErrorCode.INVALID_INPUT, "give at least one file")
    if len(paths) > MAX_ADD:
        raise PluginError(ErrorCode.INVALID_INPUT, f"at most {MAX_ADD} files per call")
    files = [str(Path(x).expanduser()) for x in dict.fromkeys(paths)]
    known = {fold(t.path): t.path for t in _read_music() if t.path}
    step(f"Apple Music has {len(known)} song files; checking which of the {len(files)} are new")

    results: dict[str, MusicAdd] = {}
    to_add: list[str] = []
    for f in files:
        p = Path(f)
        if not p.is_file():
            results[f] = MusicAdd(path=f, status="missing_file", music_path=None, error=None)
        elif p.suffix.lower() in apple_music.NOT_IN_MUSIC:
            results[f] = MusicAdd(
                path=f,
                status="unsupported_format",
                music_path=None,
                error="Apple Music can't play this format; import it into Rekordbox directly",
            )
        elif fold(f) in known:
            results[f] = MusicAdd(
                path=f, status="already_in_music", music_path=known[fold(f)], error=None
            )
        else:
            to_add.append(f)
    if to_add:
        step(f"Adding {len(to_add)} files to Apple Music; Music copies each into its media folder")
    for a in apple_music.add_files(to_add):
        results[a.path] = MusicAdd(
            path=a.path,
            status="added" if a.ok else "failed",
            music_path=a.location if a.ok else None,
            error=a.error,
        )
    rows = [results[f] for f in files if f in results]
    if to_add:
        ok = sum(r.status == "added" for r in rows)
        step(f"Apple Music added {ok} of {len(to_add)}")
    return MusicAddResult(
        added=sum(r.status == "added" for r in rows),
        already_in_music=sum(r.status == "already_in_music" for r in rows),
        not_added=sum(r.status not in {"added", "already_in_music"} for r in rows),
        files=rows,
        import_paths=[r.music_path for r in rows if r.music_path],
    )


def compare_apple_music(
    rt: Runtime,
    added_since: str | None = None,
    contains: str | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> MusicComparison:
    state = rt.load_config()
    lib = rt.library(state)
    idx = lib.index()
    if offset < 0:
        raise PluginError(ErrorCode.INVALID_INPUT, "offset must be 0 or more")
    music = _read_music()
    step(f"Read {len(music)} Apple Music tracks; matching them to {len(idx.by_id)} in Rekordbox")
    matched = apple_match.match(music, idx.by_id.values())
    totals: Counter[str] = Counter(m.status for m in matched)
    missing = [m.track for m in matched if m.status == "not_in_rekordbox"]
    if added_since:
        missing = [t for t in missing if (t.added or "") >= added_since]
    if contains:
        want = fold(contains)
        missing = [t for t in missing if want in fold(f"{t.artist} {t.title} {t.album}")]
    missing.sort(key=lambda t: t.added or "", reverse=True)
    page = min(limit or state.config.page_size, state.config.page_size)
    shown = missing[offset : offset + page]
    return MusicComparison(
        music_tracks=len(music),
        totals={
            s: totals[s]
            for s in ("same_file", "other_copy", "not_in_rekordbox", "video", "no_file")
        },
        total=len(missing),
        offset=offset,
        limit=page,
        tracks=[
            MusicTrackInfo(
                music_id=t.id,
                artist=t.artist,
                title=t.title,
                album=t.album,
                length_s=t.length_s,
                kind=t.kind,
                path=t.path or "",
                added=t.added,
            )
            for t in shown
        ],
        import_paths=[t.path for t in shown if t.path],
    )
