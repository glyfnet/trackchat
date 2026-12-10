"""redo_hot_cues: TrackChat's old hot cues move to the fixed layout (D-39)."""

from __future__ import annotations

from trackchat.core.cues import Cue
from trackchat.library.anlz import Analysis, Beat, Phrase, Structure
from trackchat.tools.phrase_cues import _track_cues

BEATS = [Beat((i % 4) + 1, 128.0, 50 + i * 469) for i in range(400)]
EDM = Analysis(
    BEATS,
    Structure(
        "high",
        400,
        (
            Phrase(1, 1, "Intro"),
            Phrase(65, 5, "Chorus"),
            Phrase(129, 3, "Down"),
            Phrase(193, 5, "Chorus"),
            Phrase(257, 6, "Outro"),
        ),
    ),
)


def _hot(cid: str, kind: int, beat: int, comment: str) -> Cue:
    return Cue(cid, "t", kind, BEATS[beat - 1].ms, -1, comment)


def test_redo_moves_trackchat_cues_and_keeps_the_users() -> None:
    existing = [
        _hot("intro", 1, 1, "Intro"),  # already right: kept
        _hot("old", 2, 33, "Intro end"),  # countdown-era cue on B: removed
        _hot("bars", 3, 337, "16 bars left"),  # removed
        _hot("mine", 6, 300, "my vocal"),  # the user's own cue on E: never touched
    ]
    tc = _track_cues(
        EDM,
        existing,
        cue_type="hot",
        bars=[32, 16],
        intro_end=True,
        scheme=None,
        replace=False,
        redo=True,
    )
    assert sorted(c.id for c in tc.remove) == ["bars", "old"]
    assert {(k, c.comment) for k, c in tc.add} == {
        (2, "Drop / Intro end"),  # the drop starts where the intro ends (D-40)
        (5, "Drop 2"),
        (8, "Breakdown"),
        (9, "Outro"),
    }
    plain = _track_cues(
        EDM, existing, cue_type="hot", bars=[32, 16], intro_end=True, scheme=None, replace=False
    )
    assert plain.remove == [] and [c.comment for _, c, _ in plain.conflicts] == ["Drop / Intro end"]
