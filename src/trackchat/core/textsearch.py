"""Ranked, typo-tolerant text search over the track index (spec §9.9, FR-86). Pure.

`TextIndex` maps every word in a track's title, artist, album, genre,
label and comment to the tracks that hold it, weighted by field. A query
word matches a library word exactly, as a prefix, inside it, or, for words
of four letters or more, by spelling similarity (shared letter trigrams,
then difflib). A track's score is the mean over query words of its best
match times the field weight, so 1.0 means every word matched exactly in
the title or artist. Built once per index, like the index itself (D-06).
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from difflib import SequenceMatcher

from trackchat.core.track import IndexedTrack, normalise

FIELD_WEIGHTS: Mapping[str, float] = {
    "title": 1.0,
    "artist": 1.0,
    "genre": 0.8,
    "album": 0.7,
    "label": 0.7,
    "comment": 0.6,
}
EXACT, PREFIX, INSIDE = 1.0, 0.9, 0.75
#: A fuzzy match scores at most this, times its difflib ratio.
FUZZY_MAX = 0.85
FUZZY_MIN_RATIO = 0.75
FUZZY_MIN_LEN = 4
#: Dropped from a query when other words remain.
STOP_WORDS = frozenset({"the", "a", "an", "and", "of", "feat", "ft", "vs", "with", "x"})

_WORD = re.compile(r"[^\W_]+")


def words(text: str) -> list[str]:
    """The words of `text` after `normalise`, in order, without repeats."""
    return list(dict.fromkeys(_WORD.findall(normalise(text))))


def _trigrams(word: str) -> set[str]:
    padded = f" {word} "
    return {padded[i : i + 3] for i in range(len(padded) - 2)}


def needed_words(count: int) -> int:
    """How many query words a track must match: all of one or two, about two thirds after."""
    return max(1, count - count // 3)


class TextIndex:
    def __init__(self, tracks: Iterable[IndexedTrack]) -> None:
        self._ids: list[str] = []
        #: word -> {track position: best field weight}
        self._postings: dict[str, dict[int, float]] = {}
        for pos, t in enumerate(tracks):
            self._ids.append(t.id)
            for name, weight in FIELD_WEIGHTS.items():
                for word in words(t.n.get(name, "")):
                    hits = self._postings.setdefault(word, {})
                    if hits.get(pos, 0.0) < weight:
                        hits[pos] = weight
        self._vocab = list(self._postings)
        self._by_trigram: dict[str, list[int]] = defaultdict(list)
        for i, word in enumerate(self._vocab):
            if len(word) >= FUZZY_MIN_LEN - 1:
                for tri in _trigrams(word):
                    self._by_trigram[tri].append(i)

    def __len__(self) -> int:
        return len(self._ids)

    def similar(self, word: str) -> dict[str, float]:
        """Library words that match `word`, with how closely (0-1]."""
        out: dict[str, float] = {}
        if word in self._postings:
            out[word] = EXACT
        if len(word) >= 2:
            for cand in self._vocab:
                if cand != word and word in cand:
                    out[cand] = PREFIX if cand.startswith(word) else INSIDE
        if len(word) >= FUZZY_MIN_LEN:
            mine = _trigrams(word)
            shared: dict[int, int] = defaultdict(int)
            for tri in mine:
                for i in self._by_trigram.get(tri, ()):
                    shared[i] += 1
            floor = max(2, len(mine) // 3)
            for i, n in shared.items():
                cand = self._vocab[i]
                if n < floor or cand in out or abs(len(cand) - len(word)) > 3:
                    continue
                ratio = SequenceMatcher(None, word, cand).ratio()
                if ratio >= FUZZY_MIN_RATIO:
                    out[cand] = FUZZY_MAX * ratio
        return out

    def search(self, text: str) -> dict[str, float]:
        """Track ID -> score (0-1] for every track that matches enough of `text`."""
        query = words(text)
        if len(query) > 1:
            query = [w for w in query if w not in STOP_WORDS] or query
        if not query:
            return {}
        totals: dict[int, float] = defaultdict(float)
        matched: dict[int, int] = defaultdict(int)
        for word in query:
            best: dict[int, float] = {}
            for cand, closeness in self.similar(word).items():
                for pos, weight in self._postings[cand].items():
                    score = closeness * weight
                    if score > best.get(pos, 0.0):
                        best[pos] = score
            for pos, score in best.items():
                totals[pos] += score
                matched[pos] += 1
        need = needed_words(len(query))
        return {
            self._ids[pos]: round(total / len(query), 3)
            for pos, total in totals.items()
            if matched[pos] >= need
        }
