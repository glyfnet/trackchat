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


class SchemeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    point: str  # Intro, Intro end, Build, Drop, Breakdown, Chorus, Outro, N bars left
    colour: str


class ColourScheme(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str  # pass as colour_scheme
    title: str
    description: str
    source: str  # where the convention comes from
    rows: list[SchemeRow]
    table: str  # the rows as a Markdown table, to show the user as it is
    svg: str = ""  # an example track with its cues in these colours (FR-120)


class ColourSchemes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Used when colour_scheme isn't given (config cue_colour_scheme).
    current: str
    schemes: list[ColourScheme]
    #: The colours in use: the current (or given) scheme with the custom colours.
    in_use: ColourScheme | None = None


class HotCuePatternInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str  # pass as hot_cue_pattern
    title: str
    description: str
    source: str  # the published guide it follows
    table: str  # pad and what it holds, as a Markdown table to show as it is


class HotCuePatterns(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current: str  # used when hot_cue_pattern isn't given
    patterns: list[HotCuePatternInfo]


class CueSettingsResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config_path: str
    hot_cue_pattern: str
    colour_scheme: str
    memory_cues: str  # every_phrase or sections
    bars_left: list[int]
    sections: list[str]  # for memory_cues "sections"
    intro_end: bool
    lead_in_bars: list[int]  # memory cues this many bars before ...
    lead_in_to: str  # ... each hot cue point (hot_cues) or every phrase change
    memory_at_hot_cues: bool  # false: no memory cue where a hot cue is
    custom_colours: dict[str, str]  # the user's colours over the scheme
    colour_table: str  # the colours in use, as a Markdown table
    message: str
