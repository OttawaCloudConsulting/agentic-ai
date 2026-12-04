"""All storage for the board: one SQLite file.

The calls here are synchronous. The tool layer runs them in worker threads, so a slow call never
blocks the event loop. One connection is shared and guarded by a lock, and every write runs in a
single `BEGIN IMMEDIATE` transaction. Writes are therefore serialized: each group's sequence
numbers are assigned in commit order with no gaps, and a reader that has seen number k has seen
everything up to k.

The file is in WAL mode with a busy timeout, so the `agent-board token` commands can change tokens
in a second process while the server is running.

Tables:

    tokens     one bearer token per principal, stored as its SHA-256 hash
    sessions   a viewer's browser session, keyed by the hash of the cookie value
    groups     a group and its next sequence number
    messages   every message; a discussion's first message also holds its status
    members    who belongs to which group, and their acknowledged read position

Messages older than the retention period are deleted, at most once an hour, when a message is
written.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from agent_board.models import (
    RECENT_LIMIT,
    RETENTION_DAYS,
    THREAD_LIST_LIMIT,
    Author,
    BoardError,
    Cursor,
    ErrorCode,
    GroupName,
    Handle,
    Membership,
    Message,
    MessageKind,
    Principal,
    Text,
    Thread,
    ThreadStatus,
    format_time,
    parse_time,
)

SESSION_LIFETIME = timedelta(hours=8)
RETENTION = timedelta(days=RETENTION_DAYS)
PURGE_INTERVAL = timedelta(hours=1)
BUSY_TIMEOUT_MS = 5000

SCHEMA = """
CREATE TABLE IF NOT EXISTS tokens (
    principal   TEXT PRIMARY KEY,
    token_hash  TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    session_hash TEXT PRIMARY KEY,
    token_hash   TEXT NOT NULL,
    expires_at   INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS groups (
    name                  TEXT PRIMARY KEY,
    created_at            TEXT NOT NULL,
    created_by_principal  TEXT NOT NULL,
    created_by_handle     TEXT NOT NULL,
    next_seq              INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    grp                  TEXT NOT NULL,
    seq                  INTEGER NOT NULL,
    thread               INTEGER NOT NULL,
    author_principal     TEXT NOT NULL,
    author_handle        TEXT NOT NULL,
    kind                 TEXT NOT NULL,
    text                 TEXT NOT NULL,
    mentions             TEXT NOT NULL,
    created_at           TEXT NOT NULL,
    thread_status        TEXT,
    closed_by_principal  TEXT,
    closed_by_handle     TEXT,
    closed_at            TEXT,
    resolution           TEXT,
    PRIMARY KEY (grp, seq)
);
CREATE INDEX IF NOT EXISTS messages_by_thread ON messages (grp, thread, seq);
CREATE INDEX IF NOT EXISTS messages_by_time ON messages (created_at);
CREATE TABLE IF NOT EXISTS members (
    principal  TEXT NOT NULL,
    handle     TEXT NOT NULL,
    grp        TEXT NOT NULL,
    joined_at  TEXT NOT NULL,
    last_seq   INTEGER NOT NULL,
    PRIMARY KEY (principal, handle, grp)
);
"""

MESSAGE_COLUMNS = (
    "grp, seq, thread, author_principal, author_handle, kind, text, mentions, created_at, "
    "thread_status, closed_by_principal, closed_by_handle, closed_at, resolution"
)


def utc_now() -> datetime:
    return datetime.now(UTC)


def not_a_thread(group: GroupName, thread: int) -> BoardError:
    return BoardError(
        ErrorCode.NOT_A_THREAD, f"{thread} is not the first post of a discussion in {group}"
    )


def not_member(group: GroupName) -> BoardError:
    return BoardError(ErrorCode.NOT_MEMBER, f"not a member of {group}")


class TokenExistsError(Exception):
    """The principal already has a token, and replacing it was not asked for."""


# --- results ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Joined:
    already_member: bool
    head: int  # highest sequence number in the group when the caller joined


@dataclass(frozen=True, slots=True)
class Appended:
    seq: int
    thread: int


@dataclass(frozen=True, slots=True)
class Closed:
    already_closed: bool
    seq: int | None  # the system message written; None when the discussion was already closed


@dataclass(frozen=True, slots=True)
class Page:
    messages: list[Message]  # oldest first, the caller's own included
    more: bool  # the page limit was reached; read again to continue


# --- row mapping ------------------------------------------------------------------------------


def to_message(row: sqlite3.Row) -> Message:
    return Message(
        group=GroupName(row["grp"]),
        seq=row["seq"],
        thread=row["thread"],
        author=Author(Principal(row["author_principal"]), Handle(row["author_handle"])),
        kind=MessageKind(row["kind"]),
        text=row["text"],
        mentions=tuple(Handle(h) for h in json.loads(row["mentions"])),
        created_at=parse_time(row["created_at"]),
    )


def to_thread(row: sqlite3.Row) -> Thread:
    closed = row["closed_at"] is not None
    return Thread(
        group=GroupName(row["grp"]),
        thread=row["seq"],
        status=ThreadStatus(row["thread_status"]),
        author=Author(Principal(row["author_principal"]), Handle(row["author_handle"])),
        text=row["text"],
        created_at=parse_time(row["created_at"]),
        closed_by=(
            Author(Principal(row["closed_by_principal"]), Handle(row["closed_by_handle"]))
            if closed
            else None
        ),
        closed_at=parse_time(row["closed_at"]) if closed else None,
        resolution=row["resolution"],
    )


# --- the store --------------------------------------------------------------------------------


class Store:
    def __init__(self, path: str | Path, *, now: Callable[[], datetime] = utc_now) -> None:
        self._path = str(path)
        if self._path != ":memory:":
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._now = now
        self._lock = threading.RLock()
        self._db = sqlite3.connect(
            self._path,
            check_same_thread=False,
            isolation_level=None,  # transactions are opened explicitly
            timeout=BUSY_TIMEOUT_MS / 1000,
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        if self._path != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = NORMAL")
        self._db.executescript(SCHEMA)
        self._last_purge: datetime | None = None

    @property
    def path(self) -> str:
        return self._path

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- low-level helpers --

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        """One write transaction. Nothing it wrote survives an exception."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def _one(self, sql: str, *params: object) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute(sql, params).fetchone()

    def _all(self, sql: str, *params: object) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, params).fetchall()

    # -- tokens --

    def create_token(self, principal: Principal, token_hash: str, *, replace: bool) -> None:
        with self._write() as db:
            exists = db.execute("SELECT 1 FROM tokens WHERE principal = ?", (principal,)).fetchone()
            if exists and not replace:
                raise TokenExistsError(principal)
            db.execute(
                "INSERT INTO tokens (principal, token_hash, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT (principal) DO UPDATE SET token_hash = excluded.token_hash, "
                "created_at = excluded.created_at",
                (principal, token_hash, format_time(self._now())),
            )

    def revoke_token(self, principal: Principal) -> bool:
        with self._write() as db:
            return db.execute("DELETE FROM tokens WHERE principal = ?", (principal,)).rowcount > 0

    def principal_for_token_hash(self, token_hash: str) -> Principal | None:
        row = self._one("SELECT principal FROM tokens WHERE token_hash = ?", token_hash)
        return None if row is None else Principal(row["principal"])

    def token_created_at(self, principal: Principal) -> datetime | None:
        row = self._one("SELECT created_at FROM tokens WHERE principal = ?", principal)
        return None if row is None else parse_time(row["created_at"])

    # -- the viewer's sessions --

    def create_session(self, session_hash: str, token_hash: str) -> None:
        expires = int((self._now() + SESSION_LIFETIME).timestamp())
        with self._write() as db:
            db.execute("DELETE FROM sessions WHERE expires_at <= ?", (self._now().timestamp(),))
            db.execute(
                "INSERT INTO sessions (session_hash, token_hash, expires_at) VALUES (?, ?, ?)",
                (session_hash, token_hash, expires),
            )

    def has_session(self, session_hash: str) -> bool:
        """Whether the session is alive and the viewer token that opened it is still the viewer's
        token. Revoking or rotating that token ends every session it opened."""
        row = self._one(
            "SELECT 1 FROM sessions s JOIN tokens t "
            "ON t.token_hash = s.token_hash AND t.principal = ? "
            "WHERE s.session_hash = ? AND s.expires_at > ?",
            Principal.VIEWER,
            session_hash,
            self._now().timestamp(),
        )
        return row is not None

    def delete_session(self, session_hash: str) -> None:
        with self._write() as db:
            db.execute("DELETE FROM sessions WHERE session_hash = ?", (session_hash,))

    # -- groups and membership --

    @staticmethod
    def _ensure_group(db: sqlite3.Connection, group: GroupName, creator: Author, now: str) -> int:
        """The group's next sequence number, creating the group first if needed."""
        db.execute(
            "INSERT INTO groups (name, created_at, created_by_principal, created_by_handle, "
            "next_seq) VALUES (?, ?, ?, ?, 1) ON CONFLICT (name) DO NOTHING",
            (group, now, creator.principal, creator.handle),
        )
        row = db.execute("SELECT next_seq FROM groups WHERE name = ?", (group,)).fetchone()
        return int(row["next_seq"])

    @staticmethod
    def _is_member(db: sqlite3.Connection, author: Author, group: GroupName) -> bool:
        row = db.execute(
            "SELECT 1 FROM members WHERE principal = ? AND handle = ? AND grp = ?",
            (author.principal, author.handle, group),
        ).fetchone()
        return row is not None

    def has_group(self, group: GroupName) -> bool:
        return self._one("SELECT 1 FROM groups WHERE name = ?", group) is not None

    def groups(self) -> list[GroupName]:
        """The name of every group."""
        return [
            GroupName(row["name"]) for row in self._all("SELECT name FROM groups ORDER BY name")
        ]

    def join(self, author: Author, group: GroupName, *, max_groups: int) -> Joined:
        """Add `author` to the group, creating the group first if needed. Joining again changes
        nothing, so the acknowledged position survives a re-join. A handle already in
        `max_groups` groups cannot join another."""
        now = format_time(self._now())
        with self._write() as db:
            if not self._is_member(db, author, group):
                count = db.execute(
                    "SELECT COUNT(*) FROM members WHERE principal = ? AND handle = ?",
                    (author.principal, author.handle),
                ).fetchone()[0]
                if count >= max_groups:
                    raise BoardError(
                        ErrorCode.INVALID_ARGUMENT,
                        f"a handle can be in at most {max_groups} groups; leave one first",
                    )
            head = self._ensure_group(db, group, author, now) - 1
            inserted = db.execute(
                "INSERT INTO members (principal, handle, grp, joined_at, last_seq) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                (author.principal, author.handle, group, now, head),
            ).rowcount
        return Joined(already_member=inserted == 0, head=head)

    def leave(self, author: Author, group: GroupName) -> None:
        with self._write() as db:
            removed = db.execute(
                "DELETE FROM members WHERE principal = ? AND handle = ? AND grp = ?",
                (author.principal, author.handle, group),
            ).rowcount
            if removed == 0:
                raise not_member(group)

    def _membership(self, row: sqlite3.Row) -> Membership:
        return Membership(
            group=GroupName(row["grp"]),
            joined_at=parse_time(row["joined_at"]),
            last_seq=row["last_seq"],
        )

    def memberships(self, author: Author) -> list[Membership]:
        rows = self._all(
            "SELECT grp, joined_at, last_seq FROM members WHERE principal = ? AND handle = ? "
            "ORDER BY grp",
            author.principal,
            author.handle,
        )
        return [self._membership(row) for row in rows]

    def membership(self, author: Author, group: GroupName) -> Membership | None:
        row = self._one(
            "SELECT grp, joined_at, last_seq FROM members "
            "WHERE principal = ? AND handle = ? AND grp = ?",
            author.principal,
            author.handle,
            group,
        )
        return None if row is None else self._membership(row)

    def acknowledge(self, author: Author, cursor: Cursor) -> dict[GroupName, int]:
        """Move stored read positions forward to `cursor`. A position that is not ahead of the
        stored one, or for a group the caller is not in, is ignored. Returns what moved."""
        moved: dict[GroupName, int] = {}
        with self._write() as db:
            for group, seq in cursor.positions.items():
                changed = db.execute(
                    "UPDATE members SET last_seq = ? "
                    "WHERE principal = ? AND handle = ? AND grp = ? AND last_seq < ?",
                    (seq, author.principal, author.handle, group, seq),
                ).rowcount
                if changed:
                    moved[group] = seq
        return moved

    # -- writing messages --

    def _purge(self, db: sqlite3.Connection, now: datetime) -> None:
        if self._last_purge is not None and now - self._last_purge < PURGE_INTERVAL:
            return
        db.execute("DELETE FROM messages WHERE created_at < ?", (format_time(now - RETENTION),))
        self._last_purge = now

    def _insert(self, db: sqlite3.Connection, message: Message, *, opens_thread: bool) -> None:
        db.execute(
            f"INSERT INTO messages ({MESSAGE_COLUMNS}) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL)",
            (
                message.group,
                message.seq,
                message.thread,
                message.author.principal,
                message.author.handle,
                message.kind,
                message.text,
                json.dumps(list(message.mentions)),
                format_time(message.created_at),
                str(ThreadStatus.OPEN) if opens_thread else None,
            ),
        )
        db.execute(
            "UPDATE groups SET next_seq = ? WHERE name = ?", (message.seq + 1, message.group)
        )

    def _root(self, db: sqlite3.Connection, group: GroupName, thread: int) -> sqlite3.Row | None:
        """The first message of a discussion, or None when `thread` is not one. A root past the
        retention period counts as gone even before the purge deletes it, so nothing can reply to
        or close a discussion that is about to disappear."""
        return db.execute(
            f"SELECT {MESSAGE_COLUMNS} FROM messages "
            "WHERE grp = ? AND seq = ? AND thread_status IS NOT NULL AND created_at >= ?",
            (group, thread, format_time(self._now() - RETENTION)),
        ).fetchone()

    def append(
        self,
        author: Author,
        group: GroupName,
        text: Text,
        *,
        kind: MessageKind = MessageKind.MESSAGE,
        mentions: tuple[Handle, ...] = (),
        thread: int | None = None,
        require_member: bool = True,
    ) -> Appended:
        """Add a message. Without `thread` it starts a discussion; with one it replies, and the
        discussion must exist and be open at the moment of the write."""
        now = self._now()
        with self._write() as db:
            # A member's group always exists, so this creates a group only for `_status`.
            if require_member and not self._is_member(db, author, group):
                raise not_member(group)
            seq = self._ensure_group(db, group, author, format_time(now))
            if thread is not None:
                root = self._root(db, group, thread)
                if root is None:
                    raise not_a_thread(group, thread)
                if root["thread_status"] == ThreadStatus.CLOSED:
                    raise BoardError(ErrorCode.THREAD_CLOSED, f"discussion {thread} is closed")
            message = Message(
                group=group,
                seq=seq,
                thread=seq if thread is None else thread,
                author=author,
                kind=kind,
                text=text,
                mentions=mentions,
                created_at=now,
            )
            self._insert(db, message, opens_thread=thread is None and kind is MessageKind.MESSAGE)
            self._purge(db, now)
        return Appended(seq=seq, thread=message.thread)

    def close_thread(
        self,
        author: Author,
        group: GroupName,
        thread: int,
        *,
        system_text: Text,
        resolution: Text | None,
    ) -> Closed:
        """Close a discussion and write one system message, atomically. Closing a closed
        discussion writes nothing."""
        now = self._now()
        with self._write() as db:
            if not self._is_member(db, author, group):
                raise not_member(group)
            root = self._root(db, group, thread)
            if root is None:
                raise not_a_thread(group, thread)
            if root["thread_status"] == ThreadStatus.CLOSED:
                return Closed(already_closed=True, seq=None)
            db.execute(
                "UPDATE messages SET thread_status = ?, closed_by_principal = ?, "
                "closed_by_handle = ?, closed_at = ?, resolution = ? WHERE grp = ? AND seq = ?",
                (
                    str(ThreadStatus.CLOSED),
                    author.principal,
                    author.handle,
                    format_time(now),
                    resolution,
                    group,
                    thread,
                ),
            )
            seq = self._ensure_group(db, group, author, format_time(now))
            system = Message(
                group=group,
                seq=seq,
                thread=thread,
                author=author,
                kind=MessageKind.SYSTEM,
                text=system_text,
                mentions=(),
                created_at=now,
            )
            self._insert(db, system, opens_thread=False)
        return Closed(already_closed=False, seq=seq)

    # -- reading messages --

    def read_after(self, group: GroupName, after_seq: int, limit: int) -> Page:
        """Up to `limit` messages numbered above `after_seq`, oldest first. The caller's own
        messages are included; callers filter them."""
        rows = self._all(
            f"SELECT {MESSAGE_COLUMNS} FROM messages WHERE grp = ? AND seq > ? "
            "ORDER BY seq LIMIT ?",
            group,
            after_seq,
            limit + 1,
        )
        return Page(messages=[to_message(r) for r in rows[:limit]], more=len(rows) > limit)

    def thread(self, group: GroupName, thread: int) -> Thread:
        """The discussion whose first message is number `thread`."""
        with self._lock:
            row = self._root(self._db, group, thread)
        if row is None:
            raise not_a_thread(group, thread)
        return to_thread(row)

    def thread_messages(self, group: GroupName, thread: int, after: int, limit: int) -> Page:
        """Up to `limit` messages of one discussion numbered above `after`, oldest first."""
        rows = self._all(
            f"SELECT {MESSAGE_COLUMNS} FROM messages WHERE grp = ? AND thread = ? AND seq > ? "
            "ORDER BY seq LIMIT ?",
            group,
            thread,
            max(after, thread - 1),
            limit + 1,
        )
        return Page(messages=[to_message(r) for r in rows[:limit]], more=len(rows) > limit)

    def recent(self, group: GroupName, head: int, exclude: Author) -> list[Message]:
        """The latest messages from other authors, up to and including number `head`."""
        rows = self._all(
            f"SELECT {MESSAGE_COLUMNS} FROM messages WHERE grp = ? AND seq <= ? "
            "AND NOT (author_principal = ? AND author_handle = ?) ORDER BY seq DESC LIMIT ?",
            group,
            head,
            exclude.principal,
            exclude.handle,
            RECENT_LIMIT,
        )
        return [to_message(r) for r in reversed(rows)]

    def count_after(self, group: GroupName, after_seq: int, exclude: Author) -> int:
        """Messages numbered above `after_seq` that `exclude` did not write."""
        row = self._one(
            "SELECT COUNT(*) AS n FROM messages WHERE grp = ? AND seq > ? "
            "AND NOT (author_principal = ? AND author_handle = ?)",
            group,
            after_seq,
            exclude.principal,
            exclude.handle,
        )
        return 0 if row is None else int(row["n"])

    def threads(self, group: GroupName, status: ThreadStatus | None) -> list[Thread]:
        """Discussions in a group, newest first. Like `_root`, it leaves out discussions past the
        retention period."""
        sql = (
            f"SELECT {MESSAGE_COLUMNS} FROM messages "
            "WHERE grp = ? AND thread_status IS NOT NULL AND created_at >= ?"
        )
        params: list[object] = [group, format_time(self._now() - RETENTION)]
        if status is not None:
            sql += " AND thread_status = ?"
            params.append(str(status))
        sql += " ORDER BY seq DESC LIMIT ?"
        params.append(THREAD_LIST_LIMIT)
        return [to_thread(r) for r in self._all(sql, *params)]
