"""Results of the phrase tools (spec §8.7, FR-103, FR-104)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from trackchat.models.track import TrackSummary


class PhraseInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str  # Intro, Up, Down, Chorus, Verse 1, Bridge, Outro...
    beat: int  # 1-based into the beat grid
    at: str  # "m:ss.mmm"
    bars: int  # length in bars, to the next phrase or the end


class CueInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str  # "hot cue A", "memory cue"
    at: str
    comment: str
    colour: str | None = None  # green, aqua, orange, red, purple...


class TrackPhrases(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track: TrackSummary
    analysed: bool  # has a beat grid
    mood: str | None  # high, mid or low; None without phrase analysis
    phrases: list[PhraseInfo]
    cues: list[CueInfo]
    #: The cues plan_phrase_cues would add now (for get_phrases' cue_type).
    would_add: list[CueInfo]
    #: Hot cues it would add on pads that already hold another cue: only with
    #: the user's yes for this track (replace_hot_cues_on).
    pads_taken: list[CueInfo] = []
