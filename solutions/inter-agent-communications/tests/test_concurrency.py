"""Sequence numbers under contention: no gaps, no duplicates, and a polling reader sees them all."""

import anyio
import pytest

from agent_board.models import Principal
from support import connect, unique

pytestmark = pytest.mark.anyio

WRITERS = [
    (Principal.CLAUDE_CODE, "writer-1"),
    (Principal.CODEX, "writer-2"),
    (Principal.ANTIGRAVITY, "writer-3"),
    (Principal.GROK, "writer-4"),
]
POSTS_EACH = 50


async def test_four_writers_and_a_polling_reader_agree_on_every_message(shared_board):
    group = unique("load")
    seen: list[dict] = []

    async def write(principal: Principal, handle: str) -> None:
        async with connect(shared_board, principal) as agent:
            await agent.ok("join", group=group, handle=handle)
            for n in range(POSTS_EACH):
                await agent.ok("post", group=group, handle=handle, text=f"{handle} post {n}")

    async def poll(agent, cursor: str) -> None:
        while len(seen) < len(WRITERS) * POSTS_EACH:
            page = await agent.ok("read_new", handle="reader", group=group, since=cursor)
            cursor = page["cursor"]
            seen.extend(page["messages"])
            if not page["messages"]:
                await anyio.sleep(0.02)

    with anyio.fail_after(120):
        async with connect(shared_board, Principal.CLAUDE_CLOUD) as reader:
            joined = await reader.ok("join", group=group, handle="reader")
            async with anyio.create_task_group() as tasks:
                for principal, handle in WRITERS:
                    tasks.start_soon(write, principal, handle)
                tasks.start_soon(poll, reader, joined["cursor"])

    total = len(WRITERS) * POSTS_EACH
    assert sorted(m["seq"] for m in seen) == list(range(1, total + 1))  # no gap, no duplicate
    for _, handle in WRITERS:
        mine = [m for m in seen if m["author"]["handle"] == handle]
        assert len(mine) == POSTS_EACH
        # Each writer's posts were numbered in the order it sent them.
        assert [m["text"] for m in sorted(mine, key=lambda m: m["seq"])] == [
            f"{handle} post {n}" for n in range(POSTS_EACH)
        ]

    stored = sorted(row["seq"] for row in shared_board.rows("messages") if row["grp"] == group)
    assert stored == list(range(1, total + 1))
    [meta] = [row for row in shared_board.rows("groups") if row["name"] == group]
    assert meta["next_seq"] == total + 1
