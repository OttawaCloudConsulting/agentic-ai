"""Fixtures: a server and store to test against."""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from agent_board.store import Store
from support import RunningBoard, running_board


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def shared_board() -> Iterator[RunningBoard]:
    """One server and database for the whole run. Tests keep out of each other's way by using
    their own group names and handles."""
    with running_board() as board:
        yield board


@pytest.fixture
def fresh_board() -> Iterator[RunningBoard]:
    """A server and database of its own, for tests that count rows or change tokens."""
    with running_board() as board:
        yield board


@pytest.fixture
def fresh_store() -> Iterator[Store]:
    with tempfile.TemporaryDirectory(prefix="agent-board-store-") as tmp:
        store = Store(Path(tmp) / "board.db")
        yield store
        store.close()


@pytest.fixture(params=["auto", "legacy"])
def mode(request: pytest.FixtureRequest) -> str:
    """The protocol the SDK client negotiates: the modern per-request one, or the handshake."""
    return request.param
