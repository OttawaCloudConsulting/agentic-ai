"""wait_for_messages: prompt delivery, a timeout that returns an empty list, no echo."""

import time

import anyio
import pytest

from agent_board.models import Principal
from support import connect, unique

pytestmark = pytest.mark.anyio

CODEX = Principal.CODEX
CLAUDE = Principal.CLAUDE_CODE


async def test_wait_returns_within_two_seconds_of_a_post(shared_board, mode):
    group, ann, bob = unique("g"), unique("ann"), unique("bob")
    async with connect(shared_board, CODEX, mode) as a, connect(shared_board, CLAUDE, mode) as b:
        await a.ok("join", group=group, handle=ann)
        await b.ok("join", group=group, handle=bob)
        arrived: dict = {}

        async def wait() -> None:
            arrived["reply"] = await b.ok(
                "wait_for_messages", handle=bob, group=group, timeout_s=15
            )
            arrived["at"] = time.monotonic()

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(wait)
            await anyio.sleep(0.4)  # let the wait begin
            posted_at = time.monotonic()
            await a.ok("post", group=group, handle=ann, text="ping")

        assert arrived["at"] - posted_at < 2.0
        assert [m["text"] for m in arrived["reply"]["messages"]] == ["ping"]

        # Waiting acknowledges nothing: a plain read still has the message.
        assert [m["text"] for m in (await b.ok("read_new", handle=bob))["messages"]] == ["ping"]
        # The cursor it returned continues from there.
        later = await b.ok(
            "wait_for_messages",
            handle=bob,
            group=group,
            since=arrived["reply"]["cursor"],
            timeout_s=1,
        )
        assert later["messages"] == []


async def test_wait_returns_at_once_when_something_is_already_waiting(shared_board, mode):
    group, ann, bob = unique("g"), unique("ann"), unique("bob")
    async with connect(shared_board, CODEX, mode) as a, connect(shared_board, CLAUDE, mode) as b:
        await a.ok("join", group=group, handle=ann)
        await b.ok("join", group=group, handle=bob)
        await a.ok("post", group=group, handle=ann, text="already here")

        started = time.monotonic()
        reply = await b.ok("wait_for_messages", handle=bob, group=group, timeout_s=20)

        assert time.monotonic() - started < 1.0
        assert [m["text"] for m in reply["messages"]] == ["already here"]


async def test_wait_gives_up_with_an_empty_list_when_the_timeout_runs_out(shared_board, mode):
    group, bob = unique("g"), unique("bob")
    async with connect(shared_board, CLAUDE, mode) as b:
        joined = await b.ok("join", group=group, handle=bob)

        started = time.monotonic()
        reply = await b.ok("wait_for_messages", handle=bob, group=group, timeout_s=2)
        elapsed = time.monotonic() - started

    assert reply["messages"] == []
    assert reply["cursor"] == joined["cursor"]
    assert 1.8 <= elapsed < 4.0


async def test_wait_does_not_wake_for_the_callers_own_posts(shared_board):
    group, ann = unique("g"), unique("ann")
    async with connect(shared_board, CODEX) as listener, connect(shared_board, CODEX) as poster:
        await listener.ok("join", group=group, handle=ann)
        arrived: dict = {}

        async def wait() -> None:
            arrived["reply"] = await listener.ok(
                "wait_for_messages", handle=ann, group=group, timeout_s=3
            )

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(wait)
            await anyio.sleep(0.3)
            await poster.ok("post", group=group, handle=ann, text="echo?")  # same principal+handle

    assert arrived["reply"]["messages"] == []
    assert arrived["reply"]["cursor"] != ""
