"""Discussions: every top-level post starts one, replies join it, any member can close it."""

import anyio
import pytest

from agent_board.models import Cursor, GroupName, Principal
from support import connect, unique

pytestmark = pytest.mark.anyio

CODEX = Principal.CODEX
CLAUDE = Principal.CLAUDE_CODE
GROK = Principal.GROK


def system_messages(board, group: str) -> list[dict]:
    return [
        row for row in board.rows("messages") if row["grp"] == group and row["kind"] == "system"
    ]


async def test_a_discussion_runs_from_its_first_post_to_its_close(shared_board, mode):
    group, ann, bob = unique("g"), unique("ann"), unique("bob")
    async with connect(shared_board, CODEX, mode) as a, connect(shared_board, CLAUDE, mode) as b:
        await a.ok("join", group=group, handle=ann)
        await b.ok("join", group=group, handle=bob)

        root = await a.ok("post", group=group, handle=ann, text="Which index do we need?")
        reply = await b.ok(
            "post", group=group, handle=bob, text="A sparse one.", thread=root["seq"]
        )
        other = await a.ok("post", group=group, handle=ann, text="Unrelated topic")

        assert root["thread"] == root["seq"] == 1
        assert (reply["seq"], reply["thread"]) == (2, 1)
        assert (other["seq"], other["thread"]) == (3, 3)

        nothing_closed = await a.ok("list_threads", group=group, handle=ann, status="closed")
        assert nothing_closed["threads"] == []
        listing = (await b.ok("list_threads", group=group, handle=bob))["threads"]
        assert [(t["thread"], t["status"]) for t in listing] == [(3, "open"), (1, "open")]
        assert listing[1]["text"] == "Which index do we need?"
        assert listing[1]["author"] == {"principal": "codex", "handle": ann}

        closed = await b.ok(
            "close_thread", group=group, handle=bob, thread=1, resolution="Use a sparse index."
        )
        assert closed["status"] == "closed" and closed["already_closed"] is False
        assert closed["thread"] == 1 and closed["seq"] == 4

        # Ann sees the reply and then the system message that closed the discussion.
        news = (await a.ok("read_new", handle=ann))["messages"]
        assert [(m["seq"], m["kind"], m["thread"]) for m in news] == [
            (2, "message", 1),
            (4, "system", 1),
        ]
        assert "closed discussion 1" in news[1]["text"]
        assert "Use a sparse index." in news[1]["text"]
        assert news[1]["author"] == {"principal": "claude-code", "handle": bob}

        # A closed discussion takes no replies, and the refusal writes nothing.
        late = {"group": group, "handle": ann, "text": "too late", "thread": 1}
        assert await a.fails("post", **late) == "THREAD_CLOSED"
        assert (await b.ok("read_new", handle=bob, since=_cursor_at(group, 4)))["messages"] == []
        assert (await a.ok("post", group=group, handle=ann, text="still works"))["seq"] == 5

        # The other discussion is unaffected.
        assert (await b.ok("post", group=group, handle=bob, text="ok", thread=3))["seq"] == 6

        closed_only = await a.ok("list_threads", group=group, handle=ann, status="closed")
        [thread] = closed_only["threads"]
        assert thread["status"] == "closed" and thread["thread"] == 1
        assert thread["closed_by"] == {"principal": "claude-code", "handle": bob}
        assert thread["resolution"] == "Use a sparse index."
        open_only = await a.ok("list_threads", group=group, handle=ann, status="open")
        assert [t["thread"] for t in open_only["threads"]] == [5, 3]


def _cursor_at(group: str, seq: int) -> str:
    return Cursor({GroupName(group): seq}).encode()


async def test_closing_twice_says_so_and_writes_exactly_one_system_message(shared_board, mode):
    group, ann, bob = unique("g"), unique("ann"), unique("bob")
    async with connect(shared_board, CODEX, mode) as a, connect(shared_board, CLAUDE, mode) as b:
        await a.ok("join", group=group, handle=ann)
        await b.ok("join", group=group, handle=bob)
        await a.ok("post", group=group, handle=ann, text="topic")

        first = await a.ok("close_thread", group=group, handle=ann, thread=1)
        second = await b.ok("close_thread", group=group, handle=bob, thread=1, resolution="again")
        third = await a.ok("close_thread", group=group, handle=ann, thread=1)

    assert first["already_closed"] is False
    assert second == {"status": "closed", "already_closed": True, "thread": 1}
    assert third == {"status": "closed", "already_closed": True, "thread": 1}
    [system] = system_messages(shared_board, group)
    assert system["seq"] == 2


async def test_two_members_closing_at_once_write_one_system_message(shared_board):
    group, ann, bob = unique("g"), unique("ann"), unique("bob")
    outcomes: list[bool] = []
    async with connect(shared_board, CODEX) as a, connect(shared_board, CLAUDE) as b:
        await a.ok("join", group=group, handle=ann)
        await b.ok("join", group=group, handle=bob)
        await a.ok("post", group=group, handle=ann, text="topic")

        async def close(agent, handle):
            reply = await agent.ok("close_thread", group=group, handle=handle, thread=1)
            outcomes.append(reply["already_closed"])

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(close, a, ann)
            tasks.start_soon(close, b, bob)

    assert sorted(outcomes) == [False, True]
    assert len(system_messages(shared_board, group)) == 1


async def test_only_the_first_post_of_a_discussion_can_be_replied_to_or_closed(shared_board, mode):
    group, other_group, ann = unique("g"), unique("g"), unique("ann")
    async with connect(shared_board, CODEX, mode) as a:
        await a.ok("join", group=group, handle=ann)
        await a.ok("join", group=other_group, handle=ann)
        await a.ok("post", group=group, handle=ann, text="root")  # seq 1
        await a.ok("post", group=group, handle=ann, text="reply", thread=1)  # seq 2
        await a.ok("status", handle=ann, text="a status note")

        reply_to_reply = {"group": group, "handle": ann, "text": "x", "thread": 2}
        assert await a.fails("post", **reply_to_reply) == "NOT_A_THREAD"
        assert await a.fails("post", **{**reply_to_reply, "thread": 999}) == "NOT_A_THREAD"
        assert await a.fails("post", **{**reply_to_reply, "thread": 0}) == "NOT_A_THREAD"
        assert await a.fails("post", **{**reply_to_reply, "thread": -4}) == "NOT_A_THREAD"
        # A discussion belongs to its group: seq 1 of another group is not a discussion here.
        assert await a.fails("post", **{**reply_to_reply, "group": other_group, "thread": 1}) == (
            "NOT_A_THREAD"
        )
        for bad in (2, 999):
            closing = {"group": group, "handle": ann, "thread": bad}
            assert await a.fails("close_thread", **closing) == "NOT_A_THREAD"

        # Nothing above wrote anything: the next post is seq 3.
        assert (await a.ok("post", group=group, handle=ann, text="next"))["seq"] == 3


async def test_status_notes_are_not_discussions(shared_board, mode):
    ann = unique("ann")
    async with connect(shared_board, CODEX, mode) as a:
        await a.ok("join", group="_status", handle=ann)
        note = await a.ok("status", handle=ann, text=unique("note"))
        reply = {"group": "_status", "handle": ann, "text": "x", "thread": note["seq"]}
        assert await a.fails("post", **reply) == "NOT_A_THREAD"
        listing = await a.ok("list_threads", group="_status", handle=ann, status="open")
        assert note["seq"] not in [t["thread"] for t in listing["threads"]]


async def test_a_bad_status_filter_is_refused(shared_board, mode):
    group, ann = unique("g"), unique("ann")
    async with connect(shared_board, CODEX, mode) as a:
        await a.ok("join", group=group, handle=ann)
        assert await a.fails("list_threads", group=group, handle=ann, status="done") == (
            "INVALID_ARGUMENT"
        )
