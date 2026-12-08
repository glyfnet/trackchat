"""Match a pasted tracklist against the library, offline (spec §9.6, FR-82). Pure.

Each line is parsed into artist and title (`01. Artist - Title [Label]`,
`12:34 Artist \u2013 Title` (en dash), `Title by Artist`, ...). Candidates come from an
inverted index of title and artist words, so a line is compared with a few
dozen tracks, not the whole library, and are scored with difflib.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

from trackchat.core.track import IndexedTrack, normalise

Status = Literal["owned", "maybe", "missing"]
OWNED_SCORE = 0.85
MAYBE_SCORE = 0.6
MAX_CANDIDATES = 300

_LEAD = re.compile(
    r"^\s*(?:\[?\d{1,2}(?::\d{2}){1,2}\]?|\d{1,3}\s*[.)\-:]|#\d+|[-*•])\s*"
)  # "01.", "1)", "12:34", "[1:02:03]", "#4", bullets
_TAIL_LABEL = re.compile(r"\s*\[[^\]]*\]\s*$")  # "[Label]" at the end
_SEP = re.compile("\\s+[-\u2013\u2014]\\s+|\\s+[-\u2013\u2014]|[-\u2013\u2014]\\s+")
_BY = re.compile(r"^(?P<title>.+?)\s+by\s+(?P<artist>.+)$", re.IGNORECASE)
_NOISE = re.compile(r"\s*[\(\[]\s*(original|extended|radio)\s+(mix|edit)\s*[\)\]]")
_FEAT = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+", re.IGNORECASE)
_ARTIST_SPLIT = re.compile(r"\s*(?:,|&|\band\b|\bx\b|\bvs\.?\b|/)\s*", re.IGNORECASE)
_WORD = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class Parsed:
    line_no: int  # 1-based, counting only non-empty lines
    raw: str
    artist: str
    title: str


def parse_line(raw: str, line_no: int = 1) -> Parsed | None:
    """Artist and title from one tracklist line, or None for a blank line."""
    text = raw.strip()
    if not text:
        return None
    text = _LEAD.sub("", text, count=1)
    text = _TAIL_LABEL.sub("", text)
    parts = _SEP.split(text, maxsplit=1)
    if len(parts) == 2 and parts[0].strip() and parts[1].strip():
        artist, title = parts[0].strip(), parts[1].strip()
    elif m := _BY.match(text):
        artist, title = m["artist"].strip(), m["title"].strip()
    else:
        artist, title = "", text.strip()
    return Parsed(line_no, raw.strip(), artist, title)


def parse(text: str) -> list[Parsed]:
    out: list[Parsed] = []
    for raw in text.splitlines():
        p = parse_line(raw, len(out) + 1)
        if p is not None:
            out.append(p)
    return out


def _title_key(title: str) -> str:
    return normalise(_FEAT.split(_NOISE.sub("", normalise(title)))[0])


def _artists(artist: str) -> set[str]:
    names = _ARTIST_SPLIT.split(_FEAT.sub(", ", normalise(artist)))
    return {n.strip() for n in names if n.strip()}


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def _artist_score(want: set[str], have: set[str]) -> float:
    """Best pairing of the line's artists with the track's, so "A & B" matches "B, A"."""
    if not want or not have:
        return 0.0
    return sum(max(_ratio(w, h) for h in have) for w in want) / len(want)


@dataclass(frozen=True)
class Match:
    track: IndexedTrack
    score: float


@dataclass(frozen=True)
class Result:
    line: Parsed
    status: Status
    matches: tuple[Match, ...]  # best first, at most 3


class Matcher:
    def __init__(self, tracks: Iterable[IndexedTrack]) -> None:
        self._tracks: list[tuple[IndexedTrack, str, set[str]]] = []
        self._index: dict[str, list[int]] = defaultdict(list)
        for t in tracks:
            title = _title_key(t.title)
            artists = _artists(t.artist) | _artists(t.remixer)
            i = len(self._tracks)
            self._tracks.append((t, title, artists))
            for w in set(_WORD.findall(title)) | {w for a in artists for w in _WORD.findall(a)}:
                self._index[w].append(i)

    def _candidates(self, words: set[str]) -> list[int]:
        """Tracks sharing a word with the line, rarest words first."""
        seen: dict[int, int] = defaultdict(int)
        for w in sorted(words, key=lambda w: len(self._index.get(w, ()))):
            for i in self._index.get(w, ()):
                seen[i] += 1
            if len(seen) >= MAX_CANDIDATES:
                break
        return sorted(seen, key=lambda i: -seen[i])[:MAX_CANDIDATES]

    def match(self, line: Parsed) -> Result:
        title = _title_key(line.title)
        artists = _artists(line.artist)
        words = set(_WORD.findall(title)) | {w for a in artists for w in _WORD.findall(a)}
        scored: list[Match] = []
        for i in self._candidates(words):
            t, t_title, t_artists = self._tracks[i]
            ts = _ratio(title, t_title)
            if artists:
                score = 0.6 * ts + 0.4 * _artist_score(artists, t_artists)
            else:  # no artist on the line: match the whole line against "artist title"
                whole = normalise(f"{' '.join(sorted(t_artists))} {t_title}")
                score = max(ts * 0.9, _ratio(title, whole))
            if score >= MAYBE_SCORE * 0.8:
                scored.append(Match(t, round(score, 3)))
        scored.sort(key=lambda m: (-m.score, m.track.id))
        best = scored[0].score if scored else 0.0
        status: Status = (
            "owned" if best >= OWNED_SCORE else "maybe" if best >= MAYBE_SCORE else "missing"
        )
        return Result(line, status, tuple(scored[:3]) if status != "missing" else ())
