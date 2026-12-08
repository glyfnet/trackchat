"""Pure parts of scripts/make_fixture.py: track choice and XML filtering (spec §12.1)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "make_fixture.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("make_fixture", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["make_fixture"] = mod
    spec.loader.exec_module(mod)
    return mod


mf = _load()


def _cands(n: int = 200) -> list[object]:
    out = []
    for i in range(n):
        out.append(
            mf.Candidate(
                id=str(1000 + i),
                file_type=[1, 4, 5, 11][i % 4],
                rating=i % 6,
                key_id=str(i % 25),
                bpm=0 if i == 7 else 12000 + i,
                has_cues=i % 10 == 0,
                has_history=i % 50 == 0,
                in_playlist=i in (3, 4, 5),
                my_tagged=i in (11, 12, 13, 14),
                dup_key="dup" if i in (20, 21) else f"t{i}",
                deleted=i in (30, 31, 32),
            )
        )
    return out


def test_choice_is_deterministic() -> None:
    a = mf.choose_tracks(_cands(), {}, 50, seed=1)
    b = mf.choose_tracks(_cands(), {}, 50, seed=1)
    c = mf.choose_tracks(_cands(), {}, 50, seed=2)
    assert a.ids == b.ids and a.roles == b.roles
    assert a.ids != c.ids


def test_coverage_first_then_fill() -> None:
    ch = mf.choose_tracks(_cands(), {}, 50, seed=1)
    ids = set(ch.ids)
    assert {"1011", "1012", "1013", "1014"} <= ids  # every My-Tagged track
    assert {"1003", "1004", "1005"} <= ids  # all playlist tracks (fewer than 5 exist)
    assert {"1020", "1021"} <= ids  # the duplicate pair
    assert "1007" in ids  # BPM 0
    assert len({k for k in ch.roles if k.startswith("key:")}) == 25
    assert len({k for k in ch.roles if k.startswith("rating:")}) == 6
    live = [i for i in ch.ids if i not in ch.roles["soft_deleted"]]
    assert len(live) == 50


def test_tombstones_only_in_their_role() -> None:
    ch = mf.choose_tracks(_cands(), {}, 50, seed=1)
    tomb = {"1030", "1031", "1032"}
    assert len(ch.roles["soft_deleted"]) == 2
    assert set(ch.roles["soft_deleted"]) <= tomb
    for role, ids in ch.roles.items():
        if role != "soft_deleted":
            assert not set(ids) & tomb, role


def test_each_smart_playlist_gets_a_match() -> None:
    matches = {"900": {"1150", "1151"}, "901": set(), "902": {"9999"}}
    ch = mf.choose_tracks(_cands(), matches, 10, seed=1)
    assert set(ch.roles["smart:900"]) & {"1150", "1151"}
    assert "smart:901" not in ch.roles
    assert "smart:902" not in ch.roles  # match is not a candidate


def test_normalise() -> None:
    assert mf.normalise("  Café   DEL Mar ") == "cafe del mar"


def test_filter_playlist_xml() -> None:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<MASTER_PLAYLIST Version="3.0.0">'
        '<PRODUCT Name="x"/><PLAYLISTS>'
        '<NODE Id="A" ParentId="0" Attribute="1"/>'
        '<NODE Id="B" ParentId="A" Attribute="0"/>'
        '<NODE Id="FF" ParentId="0" Attribute="4"/>'
        "</PLAYLISTS></MASTER_PLAYLIST>"
    )
    out = mf.filter_playlist_xml(xml, {"10", "255"})
    assert 'Id="A"' in out and 'Id="FF"' in out and 'Id="B"' not in out
    assert out.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert "<PRODUCT" in out
