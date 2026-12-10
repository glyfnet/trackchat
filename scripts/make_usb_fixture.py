"""Copy a Pioneer USB stick's library files into the test fixture (spec §12.1, T33).

Reads only. Nothing on the stick is opened for writing: files are copied with
shutil.copy2, and the copies are what tests open. Writes, all git-ignored
(FR-72), under tests/fixtures/usb/:

- PIONEER/rekordbox/*    every file there (export.pdb, exportExt.pdb, and the
                         OneLibrary and sync databases with their -wal/-shm)
- contents.tsv           relative path and size of each file under /Contents
                         (no audio is copied)
- manifest.json          when, from which volume label, file sizes and counts

Usage: uv run python scripts/make_usb_fixture.py [--volume /Volumes/NAME]

Without --volume, the one mounted volume with a PIONEER/rekordbox folder is
used. Close Rekordbox first, so it isn't syncing the stick while it's copied.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "tests" / "fixtures" / "usb"
VOLUMES = Path("/Volumes")


def find_volume() -> Path:
    found = [v for v in sorted(VOLUMES.iterdir()) if (v / "PIONEER" / "rekordbox").is_dir()]
    if len(found) != 1:
        names = ", ".join(v.name for v in found) or "none"
        sys.exit(f"Expected one Pioneer stick, found: {names}. Pass --volume.")
    return found[0]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--volume", type=Path)
    args = ap.parse_args(argv)
    vol: Path = args.volume or find_volume()
    src = vol / "PIONEER" / "rekordbox"
    if not (src / "export.pdb").is_file():
        sys.exit(f"No PIONEER/rekordbox/export.pdb on {vol}")

    from trackchat.library import processes

    if processes.rekordbox_running():
        sys.exit("Rekordbox is running. Close it so it isn't syncing the stick, then retry.")

    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    dest = OUT_DIR / "PIONEER" / "rekordbox"
    dest.mkdir(parents=True)
    sizes = {}
    for f in sorted(src.iterdir()):
        if f.is_file() and not f.name.startswith("._"):
            shutil.copy2(f, dest / f.name)
            sizes[f.name] = f.stat().st_size

    rows = []
    contents = vol / "Contents"
    if contents.is_dir():
        for f in sorted(contents.rglob("*")):
            if f.is_file() and not f.name.startswith("._"):
                rows.append(f"/{f.relative_to(vol).as_posix()}\t{f.stat().st_size}")
    (OUT_DIR / "contents.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")

    manifest = {
        "copied_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "volume": vol.name,
        "files": sizes,
        "contents_files": len(rows),
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Copied {len(sizes)} files and listed {len(rows)} audio files to {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
