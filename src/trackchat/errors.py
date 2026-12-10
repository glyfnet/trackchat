"""Stable error codes (spec §7.4) and the exception that carries them."""

from enum import StrEnum


class ErrorCode(StrEnum):
    REKORDBOX_RUNNING = "REKORDBOX_RUNNING"
    WRITES_DISABLED = "WRITES_DISABLED"
    PLAN_NOT_FOUND = "PLAN_NOT_FOUND"
    PLAN_EXPIRED = "PLAN_EXPIRED"
    PLAN_STALE = "PLAN_STALE"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    NOT_FOUND = "NOT_FOUND"
    AMBIGUOUS_PLAYLIST = "AMBIGUOUS_PLAYLIST"
    INVALID_INPUT = "INVALID_INPUT"
    UNSUPPORTED_SCHEMA = "UNSUPPORTED_SCHEMA"
    LIBRARY_NOT_FOUND = "LIBRARY_NOT_FOUND"
    LOCKED = "LOCKED"
    FFMPEG_MISSING = "FFMPEG_MISSING"
    APPLE_MUSIC_UNAVAILABLE = "APPLE_MUSIC_UNAVAILABLE"
    WRITE_FAILED = "WRITE_FAILED"
    INTERNAL = "INTERNAL"


#: Claude Code keeps only the head and tail of long error text (spec §7.4).
MAX_MESSAGE_CHARS = 2000


class PluginError(Exception):
    """An anticipated failure. The tool boundary turns it into an MCP ToolError."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def as_text(self) -> str:
        text = f"{self.code}: {self.message}"
        if len(text) > MAX_MESSAGE_CHARS:
            text = text[: MAX_MESSAGE_CHARS - 1] + "…"
        return text
