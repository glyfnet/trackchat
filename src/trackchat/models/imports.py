"""Results of the import tools (spec §8.5, FR-90 to FR-92)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from trackchat.models.steps import STEPS_DOC


class ZipEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str  # path inside the zip
    size: int
    kind: str  # audio, other (not extracted) or unsafe_path (refused)


class ZipContents(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zip_path: str
    audio_count: int
    audio_bytes: int
    other_count: int  # artwork, PDFs and so on: not extracted
    unsafe_count: int  # paths that could escape the folder: refused
    target_folder: str  # where extract_zip would put the audio (new folder)
    entries: list[ZipEntry]  # at most 200, audio first


class ZipExtracted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    folder: str
    files: list[str]  # absolute paths of the extracted audio files
    not_extracted: int  # other and unsafe entries
    steps: list[str] = Field(default_factory=list, description=STEPS_DOC)


class MusicAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str  # the file given
    status: str  # added, already_in_music, unsupported_format, missing_file or failed
    music_path: str | None  # where Music keeps it: import this path into Rekordbox
    error: str | None


class MusicAddResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    added: int
    already_in_music: int
    not_added: int
    files: list[MusicAdd]
    #: music_path of every added or already-present file, ready for plan_import.
    import_paths: list[str]
    steps: list[str] = Field(default_factory=list, description=STEPS_DOC)


class MusicTrackInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    music_id: str  # Apple Music persistent ID
    artist: str
    title: str
    album: str
    length_s: int
    kind: str
    path: str
    added: str | None  # when it was added to Apple Music


class MusicComparison(BaseModel):
    model_config = ConfigDict(extra="forbid")

    music_tracks: int  # file tracks in Apple Music
    #: Status -> count: same_file, other_copy, not_in_rekordbox, video, no_file.
    totals: dict[str, int]
    total: int  # tracks not in Rekordbox after the filters
    offset: int
    limit: int
    tracks: list[MusicTrackInfo]  # not in Rekordbox, newest first
    #: Paths of this page's tracks, ready for plan_import.
    import_paths: list[str]
    steps: list[str] = Field(default_factory=list, description=STEPS_DOC)
