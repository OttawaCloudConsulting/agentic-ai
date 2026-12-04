"""Test support: a real server on a real port, and SDK clients that call it.

Each board runs on its own SQLite file in a temporary directory. Nothing outside it is touched.
"""

from __future__ import annotations

import contextlib
import json
import socket
import sqlite3
import tempfile
import threading
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx2
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from agent_board.app import create_app
from agent_board.auth import digest
from agent_board.config import LOCAL_HOSTS, Settings
from agent_board.models import Principal
from agent_board.store import Store

ROOT = Path(__file__).resolve().parent.parent
COOKIE_NAME = "board_view"


@dataclass
class RunningBoard:
    """A running server, its store, and one token per principal."""

    url: str
    settings: Settings
    store: Store
    tokens: dict[Principal, str] = field(default_factory=dict)
    _cookie: str | None = None

    @property
    def mcp_url(self) -> str:
        return f"{self.url}/mcp"

    @property
    def viewer_cookie(self) -> str:
        """The session cookie of a person signed in with the viewer token, once per board."""
        if self._cookie is None:
            self._cookie = session_cookie(sign_in(self, self.tokens[Principal.VIEWER]))
        return self._cookie

    def rows(self, table: str) -> list[dict[str, Any]]:
        """Every row of one table, read through a connection of its own."""
        db = sqlite3.connect(self.settings.db_path)
        db.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in db.execute(f"SELECT * FROM {table}")]  # noqa: S608
        finally:
            db.close()

    def dump(self) -> str:
        """Everything stored, as one string, for "this secret is not stored" assertions."""
        return json.dumps(
            {t: self.rows(t) for t in ("tokens", "sessions", "groups", "messages", "members")},
            default=str,
        )


def sign_in(board: RunningBoard, token: str) -> httpx2.Response:
    return httpx2.post(f"{board.url}/view/login", data={"token": token})


def session_cookie(response: httpx2.Response) -> str:
    assert response.status_code == 303, response.text
    first = response.headers["set-cookie"].split(";")[0]
    name, _, value = first.partition("=")
    assert name == COOKIE_NAME and value
    return value


@contextlib.contextmanager
def serve(app: Any, sock: socket.socket | None = None) -> Iterator[str]:
    """Run an ASGI app under uvicorn on a free local port and yield its base URL."""
    sock = sock or local_socket()
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("test server did not start")
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(15)
        sock.close()


def local_socket() -> socket.socket:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    return sock


@contextlib.contextmanager
def running_board() -> Iterator[RunningBoard]:
    """A board on a fresh database, with a token for every principal."""
    with tempfile.TemporaryDirectory(prefix="agent-board-test-") as tmp:
        settings = Settings(db_path=Path(tmp) / "board.db", allowed_hosts=LOCAL_HOSTS)
        store = Store(settings.db_path)
        tokens = {}
        for principal in Principal:
            tokens[principal] = f"abt_test-{principal}-{uuid.uuid4().hex}"
            store.create_token(principal, digest(tokens[principal]), replace=False)
        try:
            with serve(create_app(settings, store)) as url:
                yield RunningBoard(url, settings, store, tokens)
        finally:
            store.close()


# --- talking to the server as an agent --------------------------------------------------------


@dataclass
class Reply:
    is_error: bool
    text: str
    data: dict[str, Any]

    @property
    def code(self) -> str:
        """The error code a failed call starts with."""
        assert self.is_error, f"expected an error, got {self.text}"
        return self.text.split(":", 1)[0]


class Agent:
    """An SDK client signed in as one principal."""

    def __init__(self, client: Client) -> None:
        self._client = client

    async def call(self, tool: str, **arguments: Any) -> Reply:
        result = await self._client.call_tool(tool, arguments)
        text = result.content[0].text  # type: ignore[union-attr]
        return Reply(result.is_error, text, {} if result.is_error else json.loads(text))

    async def ok(self, tool: str, **arguments: Any) -> dict[str, Any]:
        reply = await self.call(tool, **arguments)
        assert not reply.is_error, reply.text
        return reply.data

    async def tools(self) -> list[Any]:
        return (await self._client.list_tools()).tools

    async def fails(self, tool: str, **arguments: Any) -> str:
        """Call a tool that must fail, and return the error code its text starts with."""
        return (await self.call(tool, **arguments)).code


@contextlib.asynccontextmanager
async def connect(
    board: RunningBoard, principal: Principal, mode: str = "auto"
) -> AsyncIterator[Agent]:
    headers = {"Authorization": f"Bearer {board.tokens[principal]}"}
    timeout = httpx2.Timeout(30, read=300)
    async with httpx2.AsyncClient(headers=headers, timeout=timeout) as http:
        transport = streamable_http_client(board.mcp_url, http_client=http)
        async with Client(transport, mode=mode) as client:
            yield Agent(client)


def unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"
