"""core/keys.py (spec §9.1): the 24-entry table, parsing, compatibility, distance."""

import pytest

from claude_rekordbox.core.keys import (
    Key,
    all_keys,
    compatible,
    key_distance,
    parse_key,
    relation,
)

TABLE = [
    ("1A", "Abm", "G#m"),
    ("2A", "Ebm", "D#m"),
    ("3A", "Bbm", "A#m"),
    ("4A", "Fm", "E#m"),
    ("5A", "Cm", "B#m"),
    ("6A", "Gm", "Gm"),
    ("7A", "Dm", "Dm"),
    ("8A", "Am", "A minor"),
    ("9A", "Em", "Fbm"),
    ("10A", "Bm", "Cbm"),
    ("11A", "F#m", "Gbm"),
    ("12A", "Dbm", "C#m"),
    ("1B", "B", "Cb"),
    ("2B", "F#", "Gb"),
    ("3B", "Db", "C#"),
    ("4B", "Ab", "G#"),
    ("5B", "Eb", "D#"),
    ("6B", "Bb", "A#"),
    ("7B", "F", "E#"),
    ("8B", "C", "C major"),
    ("9B", "G", "G maj"),
    ("10B", "D", "D"),
    ("11B", "A", "A"),
    ("12B", "E", "Fb"),
]


@pytest.mark.parametrize(("camelot", "classic", "enharmonic"), TABLE)
def test_table_entry(camelot: str, classic: str, enharmonic: str) -> None:
    key = parse_key(camelot)
    assert key is not None and key.camelot == camelot
    assert key.classic == classic
    assert parse_key(classic) == key
    assert parse_key(enharmonic) == key
    assert parse_key(camelot.lower()) == key


def test_all_keys_unique() -> None:
    keys = all_keys()
    assert len(keys) == len(set(keys)) == 24


@pytest.mark.parametrize(
    "text",
    ["3a", " 8A ", "08A", "A minor", "a min", "Am", "AM", "G#m", "G♯m", "Ab minor", "Bb", "bbm"],
)
def test_parses_variants(text: str) -> None:
    assert parse_key(text) is not None


def test_mode_spellings() -> None:
    assert parse_key("AM") == parse_key("A")  # capital M means major
    assert parse_key("Am") == parse_key("8A")
    assert parse_key("bm") == parse_key("10A")
    assert parse_key("bbm") == parse_key("3A")


@pytest.mark.parametrize("text", ["", None, "13A", "0B", "H", "Am7", "8C", "minor"])
def test_rejects(text: str | None) -> None:
    assert parse_key(text) is None


def test_compatible() -> None:
    k = Key(8, "A")
    assert compatible(k) == {Key(8, "A"), Key(9, "A"), Key(7, "A"), Key(8, "B")}
    assert Key(12, "B") in compatible(Key(1, "B"))
    assert Key(1, "A") in compatible(Key(12, "A"))


def test_distance_and_relation() -> None:
    assert key_distance(Key(8, "A"), Key(8, "A")) == 0
    assert key_distance(Key(1, "A"), Key(12, "A")) == 1
    assert key_distance(Key(1, "A"), Key(7, "A")) == 6
    assert key_distance(Key(8, "A"), Key(9, "B")) == 2
    assert relation(Key(8, "A"), Key(8, "A")) == "same"
    assert relation(Key(8, "A"), Key(9, "A")) == "+1"
    assert relation(Key(1, "A"), Key(12, "A")) == "-1"
    assert relation(Key(8, "A"), Key(8, "B")) == "relative"
    assert relation(Key(8, "A"), Key(3, "B")) == "clash"
    assert str(Key(8, "A")) == "8A" and Key(8, "A").minor
