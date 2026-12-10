"""Better copies and new music from a store: what to look for, and what a
download is (spec §9.17, FR-99 to FR-101, D-34). Pure.

TrackChat never searches or downloads from a store (D-34): it says what to
look for, with a phrase to paste into the store's search, and once the user
has downloaded files it works out what each one is.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from trackchat.core.gig import LOSSY, is_alac
from trackchat.core.quality import lossless
from trackchat.core.track import IndexedTrack, normalise

Target = Literal["320", "lossless"]
#: The same tolerance rekordbox-edit uses before it calls a new file a
#: different length (survey, "FolderPath validation").
LENGTH_TOLERANCE_S = 1
#: Artist names that aren't an artist to follow.
NOT_ARTISTS = frozenset({"various artists", "various", "va", "unknown artist", "unknown"})
#: Separators between credited artists. "&" and "and" are not among them:
#: too many acts have one in their name (Above & Beyond, Chase & Status).
_SPLIT = re.compile(r"\s*[,;/]\s*|\s+(?:vs\.?|feat\.?|ft\.?|featuring)\s+", re.IGNORECASE)


_FEAT_IN_TITLE = re.compile(r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring)\s[^\)\]]*[\)\]]", re.I)
_SAME_MIX = re.compile(r"\s*[\(\[]\s*(?:original|extended)\s+mix\s*[\)\]]", re.I)


def song_key(t: IndexedTrack) -> str | None:
    """Artists (in any order) and title, ignoring case, accents, "(feat. X)",
    "(Original Mix)" and "(Extended Mix)". Stores and libraries credit the same
    song in all of these ways; the length check tells the mixes apart."""
    names = sorted({normalise(a) for a in split_artists(t.artist)})
    title = normalise(_SAME_MIX.sub("", _FEAT_IN_TITLE.sub("", t.title or "")))
    if not names or not title:
        return None
    return f"{' + '.join(names)} - {title}"


def search_phrase(t: IndexedTrack) -> str:
    """What to paste into a store's search box: artist and title, as tagged."""
    return " ".join(p for p in (t.artist.strip(), t.title.strip()) if p)


def quality_rank(t: IndexedTrack) -> int:
    """Higher is better: lossless above any lossy file, then by bitrate."""
    if lossless(t):
        return 10_000
    return t.bitrate or 0


def needs_upgrade(t: IndexedTrack, target: Target) -> bool:
    if t.format not in LOSSY or is_alac(t):
        return False
    return target == "lossless" or (t.bitrate or 0) < 320


@dataclass(frozen=True)
class Candidate:
    track: IndexedTrack
    playlist_count: int
    #: Why it is worth replacing first: plays, playlists and rating.
    score: int


def upgrade_candidates(tracks: Iterable[IndexedTrack], target: Target) -> list[Candidate]:
    """Lossy tracks below `target`, the ones that matter most first."""
    out = []
    for t in tracks:
        if not needs_upgrade(t, target):
            continue
        playlists = len(set(t.playlist_ids))
        out.append(Candidate(t, playlists, t.play_count + 5 * playlists + 3 * t.rating))
    out.sort(key=lambda c: (-c.score, c.track.bitrate or 0, c.track.id))
    return out


def split_artists(name: str) -> list[str]:
    """ "A, B feat. C" -> ["A", "B", "C"]; drops "Various Artists"."""
    parts = [p.strip() for p in _SPLIT.split(name or "")]
    return [p for p in parts if p and normalise(p) not in NOT_ARTISTS]


@dataclass
class Artist:
    name: str
    tracks: list[IndexedTrack] = field(default_factory=list)

    @property
    def plays(self) -> int:
        return sum(t.play_count for t in self.tracks)

    @property
    def rated(self) -> int:
        """Tracks rated 4 or 5 stars."""
        return sum(t.rating >= 4 for t in self.tracks)

    @property
    def newest_year(self) -> int | None:
        years = [t.release_year for t in self.tracks if t.release_year]
        return max(years) if years else None


ArtistSort = Literal["plays", "tracks", "rated", "newest"]


def artists(
    tracks: Iterable[IndexedTrack], *, include_remixers: bool = True, sort: ArtistSort = "plays"
) -> list[Artist]:
    """Every credited artist (and remixer), with their tracks. A name's most
    common spelling is shown; matching ignores case and accents."""
    by_key: dict[str, Artist] = {}
    spellings: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for t in tracks:
        names = split_artists(t.artist)
        if include_remixers:
            names += split_artists(t.remixer)
        seen: set[str] = set()
        for n in names:
            k = normalise(n)
            if k in seen:
                continue
            seen.add(k)
            spellings[k][n] += 1
            by_key.setdefault(k, Artist(n)).tracks.append(t)
    for k, a in by_key.items():
        a.name = max(spellings[k].items(), key=lambda kv: (kv[1], kv[0]))[0]
    out = list(by_key.values())
    if sort == "tracks":
        out.sort(key=lambda a: (-len(a.tracks), -a.plays, a.name.casefold()))
    elif sort == "rated":
        out.sort(key=lambda a: (-a.rated, -a.plays, a.name.casefold()))
    elif sort == "newest":
        out.sort(key=lambda a: (-(a.newest_year or 0), -a.plays, a.name.casefold()))
    else:
        out.sort(key=lambda a: (-a.plays, -len(a.tracks), a.name.casefold()))
    return out


DownloadStatus = Literal[
    "upgrade",  # a better file for a track you have: plan_upgrade_files
    "same_or_worse",  # you already have it at this quality or better
    "other_version",  # same artist and title, different length (another mix or edit)
    "new_known_artist",  # not in the library, by an artist who is
    "new",  # not in the library
    "unreadable",  # no artist and title in its tags or file name
]


@dataclass(frozen=True)
class DownloadMatch:
    file: IndexedTrack
    status: DownloadStatus
    #: For upgrade and same_or_worse: the track it replaces or matches.
    track: IndexedTrack | None = None
    #: For other_version: the library's versions of the song.
    versions: tuple[IndexedTrack, ...] = ()


def same_length(a: IndexedTrack, b: IndexedTrack) -> bool:
    """Within LENGTH_TOLERANCE_S, or a length is unknown."""
    if not a.length_s or not b.length_s:
        return True
    return abs(a.length_s - b.length_s) <= LENGTH_TOLERANCE_S


def match_downloads(
    files: Iterable[IndexedTrack], library: Iterable[IndexedTrack]
) -> list[DownloadMatch]:
    """What each downloaded file is, compared with the library.

    A file matches a track when their `song_key`s agree and the lengths are
    within LENGTH_TOLERANCE_S; otherwise it is another version of the song.
    Of several matching tracks, the lowest quality is the one to replace.
    """
    lib = list(library)
    by_key: dict[str, list[IndexedTrack]] = defaultdict(list)
    known_artists: set[str] = set()
    for t in lib:
        if (k := song_key(t)) is not None:
            by_key[k].append(t)
        known_artists.update(normalise(a) for a in split_artists(t.artist))
        known_artists.update(normalise(a) for a in split_artists(t.remixer))
    out = []
    for f in files:
        k = song_key(f)
        if k is None:
            out.append(DownloadMatch(f, "unreadable"))
            continue
        same = by_key.get(k, [])
        close = [
            t
            for t in same
            if not f.length_s
            or not t.length_s
            or abs(t.length_s - f.length_s) <= LENGTH_TOLERANCE_S
        ]
        if close:
            worst = min(close, key=lambda t: (quality_rank(t), t.id))
            status: DownloadStatus = (
                "upgrade" if quality_rank(f) > quality_rank(worst) else "same_or_worse"
            )
            out.append(DownloadMatch(f, status, track=worst))
        elif same:
            out.append(DownloadMatch(f, "other_version", versions=tuple(same)))
        elif any(normalise(a) in known_artists for a in split_artists(f.artist)):
            out.append(DownloadMatch(f, "new_known_artist"))
        else:
            out.append(DownloadMatch(f, "new"))
    return out
