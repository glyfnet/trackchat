"""core/quality.py: low-bitrate tracks and better copies (FR-84)."""

from __future__ import annotations

from trackchat.core import quality
from trackchat.core.track import IndexedTrack


def t(id: str, fmt: str, kbps: int | None, artist: str = "A", title: str = "T") -> IndexedTrack:
    return IndexedTrack(id=id, artist=artist, title=title, format=fmt, bitrate=kbps)  # type: ignore[arg-type]


def test_low_bitrate() -> None:
    assert quality.low_bitrate(t("1", "mp3", 192), 320)
    assert not quality.low_bitrate(t("1", "mp3", 320), 320)
    assert not quality.low_bitrate(t("1", "m4a", 900), 320)  # ALAC
    assert not quality.low_bitrate(t("1", "flac", 900), 320)
    assert not quality.low_bitrate(t("1", "mp3", None), 320)  # unknown bitrate


def test_audit_ranks_better_copies_and_skips_missing_files() -> None:
    low = t("1", "mp3", 128)
    lib = [
        low,
        t("2", "mp3", 320),
        t("3", "wav", 1411),
        t("4", "flac", 900),
        t("5", "mp3", 96),  # worse
        t("6", "wav", 1411, title="Other"),  # different track
        t("7", "aiff", 1411),  # file missing
    ]
    found = quality.audit([low], lib, min_bitrate=320, exists=lambda x: x.id != "7")
    assert len(found) == 1
    assert [c.id for c in found[0].better_copies] == ["3", "4", "2"]


def test_audit_reports_tracks_with_no_better_copy() -> None:
    found = quality.audit([t("1", "mp3", 128)], [], min_bitrate=320, exists=lambda x: True)
    assert found[0].better_copies == ()
