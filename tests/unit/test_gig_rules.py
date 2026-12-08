"""core/gig.py: gig readiness rules (FR-80)."""

from __future__ import annotations

from trackchat.core import gig
from trackchat.core.keys import parse_key
from trackchat.core.track import IndexedTrack


def track(id: str = "1", **kw: object) -> IndexedTrack:
    base: dict[str, object] = {
        "artist": "A",
        "title": f"T{id}",
        "format": "mp3",
        "bitrate": 320,
        "sample_rate": 44100,
        "analysed": True,
        "key": parse_key("8A"),
        "bpm": 124.0,
        "path": f"/m/{id}.mp3",
    }
    base.update(kw)
    return IndexedTrack(id=id, **base)  # type: ignore[arg-type]


def probs(t: IndexedTrack, exists: bool = True, cues: int = 2, **opts: object) -> list[str]:
    return list(gig.track_problems(t, exists=exists, cues=cues, opts=gig.Options(**opts)))  # type: ignore[arg-type]


def test_clean_track_has_no_problems() -> None:
    assert probs(track()) == []


def test_each_problem() -> None:
    assert probs(track(), exists=False) == ["missing_file"]
    assert probs(track(bitrate=192)) == ["low_bitrate"]
    assert probs(track(bitrate=192), min_bitrate=128) == []
    assert probs(track(analysed=False)) == ["not_analysed"]
    assert probs(track(), cues=0) == ["no_cues"]
    assert probs(track(key=None, bpm=None)) == ["no_key", "no_bpm"]
    assert probs(track(format="unknown")) == ["unsupported_format"]


def test_lossless_is_never_low_bitrate() -> None:
    assert probs(track(format="wav", bitrate=1411)) == []
    assert probs(track(format="m4a", bitrate=900)) == []  # ALAC


def test_older_players() -> None:
    flac = track(format="flac", bitrate=900)
    alac = track(format="m4a", bitrate=900)
    aac = track(format="m4a", bitrate=256)
    hires = track(format="wav", bitrate=4608, sample_rate=96000)
    assert probs(flac) == [] and probs(hires) == []
    assert probs(flac, older_players=True) == ["unsupported_format"]
    assert probs(alac, older_players=True) == ["unsupported_format"]
    assert probs(aac, older_players=True, min_bitrate=256) == []
    assert probs(hires, older_players=True) == ["sample_rate_too_high"]


def test_check_set_positions_repeats_and_duplicates() -> None:
    a, b = track("1"), track("2")
    copy = track("3", title="T1 (Original Mix)")  # same artist and title as a
    findings = gig.check_set(
        [a, b, a, copy],
        exists=lambda t: t.id != "2",
        cues={"1": 1, "2": 1, "3": 1},
        opts=gig.Options(),
    )
    got = [(f.position, f.problems, f.blocking) for f in findings]
    assert got == [
        (2, ("missing_file",), True),
        (3, ("repeated",), False),
        (4, ("duplicate",), False),
    ]
