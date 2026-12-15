"""An example track's cues in a colour scheme, as SVG (FR-120, D-45). Pure.

The `configure` and `cues` skills show these so the user sees a scheme
before choosing it: the phrases as a bar, hot cue pads above it and memory
cues below, each in its colour, with a legend of every point. The hex
values only approximate Rekordbox's own colours.
"""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

#: Approximate Rekordbox colours for the eight shared cue colours.
HEX = {
    "pink": "#e64bc8",
    "red": "#e23b3b",
    "orange": "#f08a2c",
    "yellow": "#e8d23a",
    "green": "#45c24b",
    "aqua": "#35c6d0",
    "blue": "#3a6fe0",
    "purple": "#9a5be0",
}
NO_COLOUR = "#9a9a9a"

WIDTH = 960
LEFT = 20
BAR_TOP = 72
BAR_HEIGHT = 30
LABEL_ROOM = 120  # below the bar, for the slanted memory cue labels
LEGEND_COLUMNS = 4


def _hex(colour: str | None) -> str:
    return HEX.get(colour or "", NO_COLOUR)


def render(
    title: str,
    total_beats: int,
    spans: Sequence[tuple[int, int, str]],
    memory: Sequence[tuple[int, str, str | None]],
    hot: Sequence[tuple[str, int, str, str | None]],
    legend: Sequence[tuple[str, str]],
) -> str:
    """spans: (first beat, end beat, phrase); memory: (beat, name, colour);
    hot: (pad letter, beat, name, colour); legend: (point, colour)."""
    inner = WIDTH - 2 * LEFT

    def x(beat: int) -> float:
        return round(LEFT + (beat - 1) / max(total_beats, 1) * inner, 1)

    legend_top = BAR_TOP + BAR_HEIGHT + LABEL_ROOM
    legend_rows = -(-len(legend) // LEGEND_COLUMNS)
    height = legend_top + 22 * legend_rows + 16
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
        f'viewBox="0 0 {WIDTH} {height}" font-family="Helvetica, Arial, sans-serif">',
        f'<rect width="{WIDTH}" height="{height}" fill="#1b1b1b"/>',
        f'<text x="{LEFT}" y="22" fill="#ffffff" font-size="15" font-weight="bold">'
        f"{escape(title)}</text>",
    ]
    for i, (start, end, name) in enumerate(spans):
        x0, x1 = x(start), x(end)
        fill = "#2c2c2c" if i % 2 else "#383838"
        out.append(
            f'<rect x="{x0}" y="{BAR_TOP}" width="{round(x1 - x0, 1)}" '
            f'height="{BAR_HEIGHT}" fill="{fill}"/>'
        )
        if x1 - x0 > 40:
            out.append(
                f'<text x="{round(x0 + 4, 1)}" y="{BAR_TOP + 19}" fill="#cfcfcf" '
                f'font-size="11">{escape(name)}</text>'
            )
    for letter, beat, name, colour in hot:
        cx = x(beat)
        out += [
            f'<line x1="{cx}" y1="54" x2="{cx}" y2="{BAR_TOP + BAR_HEIGHT}" '
            f'stroke="{_hex(colour)}" stroke-width="2"/>',
            f'<rect x="{round(cx - 10, 1)}" y="34" width="20" height="20" rx="3" '
            f'fill="{_hex(colour)}"><title>{escape(f"{letter}: {name}")}</title></rect>',
            f'<text x="{cx}" y="48.5" fill="#000000" font-size="12" font-weight="bold" '
            f'text-anchor="middle">{escape(letter)}</text>',
        ]
    for beat, name, colour in memory:
        cx = x(beat)
        tip = BAR_TOP + BAR_HEIGHT + 2
        out += [
            f'<polygon points="{cx},{tip} {round(cx - 6, 1)},{tip + 10} '
            f'{round(cx + 6, 1)},{tip + 10}" fill="{_hex(colour)}">'
            f"<title>{escape(name)}</title></polygon>",
            f'<text x="0" y="0" fill="{_hex(colour)}" font-size="10" '
            f'transform="translate({cx},{tip + 22}) rotate(45)">{escape(name)}</text>',
        ]
    column = inner / LEGEND_COLUMNS
    for i, (point, colour) in enumerate(legend):
        lx = round(LEFT + (i % LEGEND_COLUMNS) * column, 1)
        ly = legend_top + 22 * (i // LEGEND_COLUMNS)
        out += [
            f'<rect x="{lx}" y="{ly}" width="14" height="14" rx="2" fill="{_hex(colour)}"/>',
            f'<text x="{round(lx + 20, 1)}" y="{ly + 11}" fill="#e0e0e0" font-size="12">'
            f"{escape(point)}: {escape(colour)}</text>",
        ]
    out.append("</svg>")
    return "\n".join(out)
