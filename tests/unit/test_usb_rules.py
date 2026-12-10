"""core/usb.py: USB readiness across a folder of playlists (FR-88)."""

from __future__ import annotations

from collections.abc import Sequence

from trackchat.core import gig, usb
from trackchat.core.keys import parse_key
from trackchat.core.track import IndexedTrack

MB = 1_000_000


def track(id: str, **kw: object) -> IndexedTrack:
    base: dict[str, object] = {
        "artist": "A",
        "title": f"T{id}",
        "format": "mp3",
        "bitrate": 320,
        "sample_rate": 44100,
        "analysed": True,
        "key": parse_key("8A"),
        "bpm": 124.0,
        "length_s": 300,
        "path": f"/m/{id}.mp3",
    }
    base.update(kw)
    return IndexedTrack(id=id, **base)  # type: ignore[arg-type]


def check(
    playlists: Sequence[tuple[str, Sequence[IndexedTrack]]],
    sizes: dict[str, int | None] | None = None,
    capacity: int | None = None,
    **opts: object,
) -> usb.Report:
    sizes = sizes or {}
    ids = {t.id for _, ts in playlists for t in ts}
    return usb.check_stick(
        playlists,
        file_size=lambda t: sizes.get(t.id, 10 * MB),
        cues=dict.fromkeys(ids, 2),
        opts=gig.Options(**opts),  # type: ignore[arg-type]
        capacity_bytes=capacity,
    )


def test_tracks_in_several_playlists_count_once() -> None:
    a, b, c = track("1"), track("2"), track("3")
    r = check([("USB/One", [a, b]), ("USB/Two", [b, c])])
    assert r.track_count == 3 and r.total_bytes == 30 * MB and r.total_length_s == 900
    assert r.ready and r.findings == [] and r.totals == {}
    assert [(p.path, p.track_count, p.ready) for p in r.playlists] == [
        ("USB/One", 2, True),
        ("USB/Two", 2, True),
    ]
    assert r.fits is None


def test_a_missing_file_blocks_every_playlist_that_holds_it() -> None:
    a, b = track("1"), track("2")
    r = check([("USB/One", [a]), ("USB/Two", [b, a])], sizes={"1": None})
    assert not r.ready
    assert [p.ready for p in r.playlists] == [False, False]
    (f,) = r.findings
    assert f.track.id == "1" and f.blocking and f.file_bytes is None
    assert f.playlists == ("USB/One", "USB/Two")
    assert r.totals == {"missing_file": 1}
    assert r.total_bytes == 10 * MB  # only files that exist


def test_blocking_findings_come_first() -> None:
    low = track("1", artist="Aaa", bitrate=128)
    gone = track("2", artist="Zzz")
    r = check([("P", [low, gone])], sizes={"2": None})
    assert [f.track.id for f in r.findings] == ["2", "1"]


def test_repeats_and_duplicates_are_counted_per_playlist() -> None:
    a = track("1")
    other = track("9")  # a different track
    same = track("8", title="T1")  # another copy of "1": same artist and title
    r = check([("P", [a, a, same]), ("Q", [a, other])])
    assert r.totals == {"repeated": 1, "duplicate": 1}
    assert r.playlists[0].totals == {"repeated": 1, "duplicate": 1}
    assert r.playlists[1].totals == {}
    assert r.ready  # warnings only


def test_files_too_big_for_fat32_warn() -> None:
    wav = track("1", format="wav", bitrate=1411)
    r = check([("P", [wav])], sizes={"1": usb.FAT32_MAX_BYTES + 1})
    assert r.totals == {usb.TOO_BIG: 1} and r.ready
    assert check([("P", [wav])], sizes={"1": usb.FAT32_MAX_BYTES}).totals == {}


def test_capacity_keeps_headroom() -> None:
    a = track("1")
    assert check([("P", [a])], sizes={"1": 95 * MB}, capacity=100 * MB).fits is True
    assert check([("P", [a])], sizes={"1": 96 * MB}, capacity=100 * MB).fits is False


def test_older_players_rules_carry_over() -> None:
    flac = track("1", format="flac", bitrate=900)
    assert check([("P", [flac])]).ready
    r = check([("P", [flac])], older_players=True)
    assert not r.ready and r.totals == {"unsupported_format": 1}
