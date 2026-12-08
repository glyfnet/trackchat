"""Draw .claude-plugin/icon.png: a plain record, no third-party branding (D-23).

Stdlib only, so it runs anywhere: `uv run python scripts/make_icon.py`.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

SIZE = 512
BG = (24, 26, 33)
DISC = (40, 42, 52)
GROOVE = (58, 61, 74)
LABEL = (232, 93, 63)
HOLE = BG
OUT = Path(__file__).resolve().parents[1] / ".claude-plugin" / "icon.png"


def colour(x: float, y: float) -> tuple[int, int, int]:
    r = math.hypot(x - SIZE / 2, y - SIZE / 2)
    if r > SIZE * 0.46:
        return BG
    if r < SIZE * 0.025:
        return HOLE
    if r < SIZE * 0.16:
        return LABEL
    if r > SIZE * 0.2 and int(r) % 9 == 0:
        return GROOVE
    return DISC


def blend(x: int, y: int) -> bytes:
    """4x supersampling for smooth edges."""
    acc = [0, 0, 0]
    for dx in (0.125, 0.375, 0.625, 0.875):
        for dy in (0.125, 0.375, 0.625, 0.875):
            c = colour(x + dx, y + dy)
            for i in range(3):
                acc[i] += c[i]
    return bytes(v // 16 for v in acc)


def png(width: int, height: int, rows: list[bytes]) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\0" + row for row in rows)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def main() -> None:
    rows = [b"".join(blend(x, y) for x in range(SIZE)) for y in range(SIZE)]
    OUT.write_bytes(png(SIZE, SIZE, rows))


if __name__ == "__main__":
    main()
