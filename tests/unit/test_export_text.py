"""core/export.py: M3U8, CSV and setlist text (FR-83)."""

from __future__ import annotations

import csv
import io

from trackchat.core import export
from trackchat.core.keys import parse_key
from trackchat.core.track import IndexedTrack

TRACKS = [
    IndexedTrack(
        id="1",
        artist="A, B",
        title='Say "Hi"',
        bpm=124.0,
        key=parse_key("8A"),
        length_s=372,
        path="/m/a.mp3",
        genre="House",
        rating=4,
    ),
    IndexedTrack(id="2", artist="", title="Untitled", length_s=3725, path="C:\\m\\b.wav"),
]


def test_mmss() -> None:
    assert (
        export.mmss(372) == "6:12" and export.mmss(3725) == "1:02:05" and export.mmss(-3) == "0:00"
    )


def test_m3u8() -> None:
    text = export.m3u8(TRACKS)
    assert text.splitlines() == [
        "#EXTM3U",
        '#EXTINF:372,A, B - Say "Hi"',
        "/m/a.mp3",
        "#EXTINF:3725,Untitled",
        "C:\\m\\b.wav",
    ]


def test_csv_round_trips_and_can_drop_paths() -> None:
    rows = list(csv.DictReader(io.StringIO(export.to_csv(TRACKS))))
    assert rows[0]["artist"] == "A, B" and rows[0]["title"] == 'Say "Hi"'
    assert rows[0]["key"] == "8A" and rows[0]["bpm"] == "124" and rows[0]["length"] == "6:12"
    assert rows[1]["key"] == "" and rows[1]["path"] == "C:\\m\\b.wav"
    no_paths = export.to_csv(TRACKS, with_paths=False)
    assert "path" not in no_paths.splitlines()[0] and "/m/a.mp3" not in no_paths


def test_setlist() -> None:
    lines = export.setlist("Gigs/Friday", TRACKS).splitlines()
    assert lines[0] == "Gigs/Friday" and lines[1] == "2 tracks, 1:08:17"
    assert lines[3].startswith("1. 8A     124  A, B - Say") and lines[3].endswith("(6:12)")
    assert lines[4].startswith("2. -        -  Untitled")


def test_filename_is_safe() -> None:
    assert export.filename('Fri/Sat: "Peak"?', "setlist") == "Fri_Sat_ _Peak_.txt"
    assert export.filename("...", "csv") == "playlist.csv"
