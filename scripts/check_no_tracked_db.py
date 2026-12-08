"""Fail if git tracks any database file or anything under tests/fixtures/ (FR-72)."""

import subprocess
import sys


def main() -> int:
    out = subprocess.run(
        ["git", "ls-files", "-z"], check=True, capture_output=True, text=True
    ).stdout
    bad = [
        path
        for path in out.split("\0")
        if path
        and (
            path.startswith("tests/fixtures/")
            or path.endswith((".db", ".db-wal", ".db-shm", ".pdb"))
        )
    ]
    if bad:
        print("Tracked library files must never be committed (FR-72):", file=sys.stderr)
        for path in bad:
            print(f"  {path}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
