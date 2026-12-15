"""_track_cues: redo_hot_cues (D-39), lead-ins and memory cues at hot cues (FR-116)."""

from __future__ import annotations

from pathlib import Path

from trackchat.config import Config, ConfigState
from trackchat.core.cues import Cue
from trackchat.library.anlz import Analysis, Beat, Phrase, Structure
from trackchat.tools.phrase_cues import _prefs, _track_cues

PREFS = _prefs(ConfigState(Config(), Path("config.toml")))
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
    tc = _track_cues(EDM, existing, cue_type="hot", prefs=PREFS, colours=False, redo=True)
    assert sorted(c.id for c in tc.remove) == ["bars", "old"]
    assert {(k, c.comment) for k, c in tc.add} == {
        (2, "Drop"),  # the drop starts where the intro ends: named for the phrase (D-41)
        (5, "Drop 2"),
        (8, "Breakdown"),
        (9, "Outro"),
    }
    plain = _track_cues(EDM, existing, cue_type="hot", prefs=PREFS, colours=False)
    assert plain.remove == [] and [c.comment for _, c, _ in plain.conflicts] == ["Drop"]


# Phrases off the 16-bar grid, so lead-ins don't all land on phrase starts.
ODD = Analysis(
    BEATS,
    Structure(
        "high",
        400,
        (
            Phrase(1, 1, "Intro"),
            Phrase(97, 5, "Chorus"),
            Phrase(161, 3, "Down"),
            Phrase(289, 5, "Chorus"),
            Phrase(353, 6, "Outro"),
        ),
    ),
)


def _beats(tc: object, kind: int) -> dict[int, str]:
    return {c.beat: c.comment for k, c in tc.add if k == kind}  # type: ignore[attr-defined]


def test_lead_ins_before_every_phrase_and_no_memory_cue_on_a_hot_cue() -> None:
    state = ConfigState(Config(), Path("config.toml"))
    old = _track_cues(ODD, [], cue_type="both", prefs=PREFS, colours=False)
    hot = {c.beat for k, c in old.add if k > 0}
    assert hot <= set(_beats(old, 0))  # D-32 default: memory cues there too

    prefs = _prefs(
        state,
        hot_cue_pattern="groove_bank",
        lead_in_to="every_phrase",
        memory_at_hot_cues=False,
        bars_left=[],
    )
    tc = _track_cues(ODD, [], cue_type="both", prefs=prefs, colours=False)
    pads = {k: c.beat for k, c in tc.add if k > 0}
    # A, C, D, G, H; no groove: the intro runs straight into the drop
    assert pads == {1: 1, 3: 97, 5: 161, 8: 289, 9: 353}
    memory = _beats(tc, 0)
    assert not set(memory) & set(pads.values())  # FR-116: none on a hot cue
    # Lead-ins before every phrase change, where nothing is yet.
    assert memory == {33: "16 bars before Drop", 225: "16 bars before Drop 2"}

    # Before hot cues only, the same here: every phrase is a hot cue point.
    hot_only = _prefs(state, hot_cue_pattern="groove_bank", memory_at_hot_cues=False, bars_left=[])
    assert _beats(_track_cues(ODD, [], cue_type="both", prefs=hot_only, colours=False), 0) == (
        memory
    )
    # An existing hot cue counts too, for memory cues alone.
    mine = [_hot("mine", 2, 97, "my drop")]
    alone = _track_cues(ODD, mine, cue_type="memory", prefs=prefs, colours=False)
    assert 97 not in _beats(alone, 0) and 161 in _beats(alone, 0)


def test_memory_cue_on_a_hot_cue_takes_its_colour() -> None:
    """FR-117: a memory cue on a hot cue's spot is coloured like the hot cue."""
    state = ConfigState(Config(), Path("config.toml"))
    prefs = _prefs(state, bars_left=[], lead_in_bars=[])
    existing = [
        Cue("mine", "t", 2, BEATS[96].ms, -1, "my drop", colour=22),  # green hot cue
        Cue("old", "t", 0, BEATS[160].ms, -1, "Intro end"),  # older memory cue name
        Cue("hot", "t", 5, BEATS[160].ms, -1, "Breakdown", colour=1),  # blue
    ]
    tc = _track_cues(ODD, existing, cue_type="memory", prefs=prefs)
    new = {c.beat: c.colour for k, c in tc.add if k == 0}
    assert new[97] == "green"  # a Drop is red, but the hot cue there is green
    assert new[1] == "green" and new[289] == "red"  # no hot cue: the scheme's colour
    assert [(c.id, col) for c, col in tc.recolour] == [("old", "blue")]  # not aqua

    both = _track_cues(ODD, [], cue_type="both", prefs=prefs)
    memory = {c.beat: c.colour for k, c in both.add if k == 0}
    hot = {c.beat: c.colour for k, c in both.add if k > 0}
    assert all(memory[b] == col for b, col in hot.items() if b in memory)
