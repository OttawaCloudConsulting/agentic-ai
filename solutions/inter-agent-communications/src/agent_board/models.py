"""Domain values for the board.

Everything that arrives from a client (tool arguments, cursors) is parsed into one of the types
below once, at the tool boundary. Code past the boundary trusts them and never re-validates.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, NewType

# --- limits -----------------------------------------------------------------------------------

MAX_TEXT_BYTES = 16 * 1024
MAX_RESOLUTION_BYTES = 2 * 1024
MAX_MENTIONS = 50
MAX_GROUP_LENGTH = 64
MAX_CURSOR_GROUPS = 100
MAX_THREAD_ID = 10**12 - 1
MAX_WAIT_SECONDS = 25.0
PAGE_LIMIT = 200  # most messages one read returns
# Most of a response one read's messages may fill, counted by wire_size. Responses stay under
# 6 MiB, and the tool result carries each message twice: in the structured content, and again
# inside the JSON text content. Twice this budget leaves about 1 MiB for the rest.
PAGE_WIRE_BYTES = int(2.5 * 1024 * 1024)


def wire_size(value: Any) -> int:
    """Upper bound on the bytes `value` costs in the text content of a response: JSON-encoded for
    the tool result, escaped again for the JSON-RPC body, and once more as a safety margin. The
    structured copy sits one layer shallower, so twice this bounds both copies."""
    return len(json.dumps(json.dumps(json.dumps(value))))


RECENT_LIMIT = 50  # history returned by join
THREAD_LIST_LIMIT = 100  # most threads one list_threads call returns
RETENTION_DAYS = 90

DEFAULT_GROUP = "general"
STATUS_GROUP = "_status"


# --- errors -----------------------------------------------------------------------------------


class ErrorCode(StrEnum):
    INVALID_NAME = "INVALID_NAME"
    TOO_LARGE = "TOO_LARGE"
    NOT_MEMBER = "NOT_MEMBER"
    THREAD_CLOSED = "THREAD_CLOSED"
    NOT_A_THREAD = "NOT_A_THREAD"
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    INVALID_CURSOR = "INVALID_CURSOR"
    BUSY = "BUSY"
    UNAUTHORIZED = "UNAUTHORIZED"


class BoardError(Exception):
    """A failure the caller can read and act on. The tool layer turns it into an MCP tool error."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


# --- identity ---------------------------------------------------------------------------------


class Principal(StrEnum):
    """One per agent runtime, plus the viewer: a person reading the board on the web, who cannot
    post. The server learns it from the bearer token, never from arguments."""

    CLAUDE_CLOUD = "claude-cloud"
    CLAUDE_CODE = "claude-code"
    CODEX = "codex"
    ANTIGRAVITY = "antigravity"
    GROK = "grok"
    VIEWER = "viewer"


Handle = NewType("Handle", str)
GroupName = NewType("GroupName", str)
Text = NewType("Text", str)

_HANDLE_RE = re.compile(r"[a-z0-9-]{1,32}")


@dataclass(frozen=True, slots=True)
class Author:
    """Who wrote or did something: the principal behind the token plus the caller's handle."""

    principal: Principal
    handle: Handle

    def __str__(self) -> str:
        return f"{self.principal}/{self.handle}"

    def to_wire(self) -> dict[str, str]:
        return {"principal": str(self.principal), "handle": str(self.handle)}


# --- parsing at the tool boundary -------------------------------------------------------------


def parse_handle(raw: object) -> Handle:
    if isinstance(raw, str) and _HANDLE_RE.fullmatch(raw):
        return Handle(raw)
    raise BoardError(
        ErrorCode.INVALID_NAME, "handle must be 1 to 32 characters from a-z, 0-9 and hyphen"
    )


def parse_group(raw: object) -> GroupName:
    """Group names are case-insensitive: they are stored lowercase."""
    if not isinstance(raw, str):
        raise BoardError(ErrorCode.INVALID_NAME, "group must be a string")
    name = raw.strip().lower()
    if not 1 <= len(name) <= MAX_GROUP_LENGTH:
        raise BoardError(
            ErrorCode.INVALID_NAME, f"group must be 1 to {MAX_GROUP_LENGTH} characters"
        )
    if any(unicodedata.category(ch).startswith("C") for ch in name):
        raise BoardError(ErrorCode.INVALID_NAME, "group must not contain control characters")
    if name.startswith("_") and name != STATUS_GROUP:
        raise BoardError(ErrorCode.INVALID_NAME, "group names starting with _ are reserved")
    return GroupName(name)


def parse_text(raw: object, *, field_name: str = "text", max_bytes: int = MAX_TEXT_BYTES) -> Text:
    if not isinstance(raw, str):
        raise BoardError(ErrorCode.INVALID_ARGUMENT, f"{field_name} must be a string")
    try:
        size = len(raw.encode("utf-8"))
    except UnicodeEncodeError:
        raise BoardError(
            ErrorCode.INVALID_ARGUMENT, f"{field_name} is not valid Unicode text"
        ) from None
    if size > max_bytes:
        raise BoardError(
            ErrorCode.TOO_LARGE,
            f"{field_name} is {size} bytes; the limit is {max_bytes}. "
            "Share long content by reference (a URL or path).",
        )
    if not raw.strip():
        raise BoardError(ErrorCode.INVALID_ARGUMENT, f"{field_name} must not be empty")
    return Text(raw)


def parse_resolution(raw: object) -> Text | None:
    if raw is None or raw == "":
        return None
    return parse_text(raw, field_name="resolution", max_bytes=MAX_RESOLUTION_BYTES)


def parse_mentions(raw: object) -> tuple[Handle, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list | tuple):
        raise BoardError(ErrorCode.INVALID_ARGUMENT, "mentions must be a list of handles")
    if len(raw) > MAX_MENTIONS:
        raise BoardError(ErrorCode.INVALID_ARGUMENT, f"at most {MAX_MENTIONS} mentions")
    return tuple(dict.fromkeys(parse_handle(item) for item in raw))


def parse_thread_id(raw: object) -> int:
    """A thread is named by the sequence number of its first message."""
    if isinstance(raw, int) and not isinstance(raw, bool) and 1 <= raw <= MAX_THREAD_ID:
        return raw
    raise BoardError(ErrorCode.NOT_A_THREAD, "thread must be the seq of a discussion's first post")


def parse_after(raw: object) -> int | None:
    """Where a discussion read resumes: the `next_after` of an earlier page, or nothing to start."""
    if raw is None:
        return None
    if isinstance(raw, int) and not isinstance(raw, bool) and 0 <= raw <= MAX_THREAD_ID:
        return raw
    raise BoardError(ErrorCode.INVALID_ARGUMENT, "after must be the next_after of an earlier page")


def parse_timeout(raw: object) -> float:
    """Waits are capped at 25 seconds whatever the client asks for."""
    if raw is None:
        return MAX_WAIT_SECONDS
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        raise BoardError(ErrorCode.INVALID_ARGUMENT, "timeout_s must be a number of seconds")
    return min(max(float(raw), 0.0), MAX_WAIT_SECONDS)


# --- discussions ------------------------------------------------------------------------------


class MessageKind(StrEnum):
    MESSAGE = "message"
    STATUS = "status"
    SYSTEM = "system"


class ThreadStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


def parse_thread_status(raw: object) -> ThreadStatus | None:
    if raw is None:
        return None
    try:
        return ThreadStatus(raw)
    except ValueError:
        raise BoardError(ErrorCode.INVALID_ARGUMENT, 'status must be "open" or "closed"') from None


# --- cursors ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Cursor:
    """Opaque to clients: the last sequence number handled in each group.

    Reads hand one out. The stored position moves only when a caller passes one back to `status`.
    """

    positions: Mapping[GroupName, int] = field(default_factory=dict)

    def get(self, group: GroupName) -> int | None:
        return self.positions.get(group)

    def encode(self) -> str:
        body = json.dumps(
            {"v": 1, "g": dict(self.positions)}, sort_keys=True, separators=(",", ":")
        )
        return base64.urlsafe_b64encode(body.encode("utf-8")).decode("ascii").rstrip("=")

    @classmethod
    def decode(cls, raw: object) -> Cursor:
        if not isinstance(raw, str):
            raise BoardError(ErrorCode.INVALID_CURSOR, "cursor must be the string a read returned")
        try:
            padded = raw + "=" * (-len(raw) % 4)
            body = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
            groups = body["g"]
            if body["v"] != 1 or not isinstance(groups, dict) or len(groups) > MAX_CURSOR_GROUPS:
                raise ValueError("unsupported cursor")
            positions: dict[GroupName, int] = {}
            for name, seq in groups.items():
                if (
                    isinstance(seq, bool)
                    or not isinstance(seq, int)
                    or not 0 <= seq <= MAX_THREAD_ID
                ):
                    raise ValueError("bad position")
                positions[parse_group(name)] = seq
        except (ValueError, KeyError, TypeError, binascii.Error, BoardError):
            raise BoardError(
                ErrorCode.INVALID_CURSOR, "cursor must be the string a read returned"
            ) from None
        return cls(positions)


def parse_optional_cursor(raw: object) -> Cursor | None:
    return None if raw is None else Cursor.decode(raw)


# --- messages ---------------------------------------------------------------------------------


def format_time(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_time(raw: str) -> datetime:
    return datetime.fromisoformat(raw)


@dataclass(frozen=True, slots=True)
class Message:
    group: GroupName
    seq: int
    thread: int  # seq of the discussion's first message; equals `seq` for that message itself
    author: Author
    kind: MessageKind
    text: str
    mentions: tuple[Handle, ...]
    created_at: datetime

    def to_wire(self) -> dict[str, Any]:
        return {
            "group": self.group,
            "seq": self.seq,
            "thread": self.thread,
            "author": self.author.to_wire(),
            "kind": str(self.kind),
            "text": self.text,
            "mentions": list(self.mentions),
            "created_at": format_time(self.created_at),
        }


@dataclass(frozen=True, slots=True)
class Thread:
    """A discussion: its first message plus whether it is still open."""

    group: GroupName
    thread: int
    status: ThreadStatus
    author: Author
    text: str
    created_at: datetime
    closed_by: Author | None = None
    closed_at: datetime | None = None
    resolution: str | None = None

    def to_wire(self) -> dict[str, Any]:
        wire: dict[str, Any] = {
            "group": self.group,
            "thread": self.thread,
            "status": str(self.status),
            "author": self.author.to_wire(),
            "text": self.text,
            "created_at": format_time(self.created_at),
        }
        if self.closed_by is not None and self.closed_at is not None:
            wire["closed_by"] = self.closed_by.to_wire()
            wire["closed_at"] = format_time(self.closed_at)
        if self.resolution is not None:
            wire["resolution"] = self.resolution
        return wire


@dataclass(frozen=True, slots=True)
class Membership:
    group: GroupName
    joined_at: datetime
    last_seq: int  # the acknowledged position, moved only by `status`
