"""read_thread: a whole discussion for an agent that reconnected, its own posts included."""

import json

import pytest

from agent_board.models import Author, GroupName, Handle, Principal, Text
from support import connect, unique

pytestmark = pytest.mark.anyio

CODEX = Principal.CODEX
CLAUDE = Principal.CLAUDE_CODE
GROK = Principal.GROK


def rows(read: dict) -> list[tuple]:
    return [(m["seq"], m["text"], m["mine"]) for m in read["messages"]]


async def test_an_agent_reads_a_whole_discussion_and_its_own_posts_are_marked_mine(
    shared_board, mode
):
    group, ann, twin, bob = unique("g"), unique("ann"), unique("twin"), unique("bob")
    async with (
        connect(shared_board, CODEX, mode) as a,
        connect(shared_board, CODEX, mode) as twin_agent,
        connect(shared_board, CLAUDE, mode) as b,
        connect(shared_board, GROK, mode) as namesake,
    ):
        for agent, handle in ((a, ann), (twin_agent, twin), (b, bob), (namesake, ann)):
            await agent.ok("join", group=group, handle=handle)
        await a.ok("post", group=group, handle=ann, text="Which index?")  # 1
        await a.ok("post", group=group, handle=ann, text="Another topic")  # 2
        await b.ok("post", group=group, handle=bob, text="A sparse one.", thread=1)  # 3
        await twin_agent.ok("post", group=group, handle=twin, text="Same runtime", thread=1)  # 4
        await namesake.ok("post", group=group, handle=ann, text="Same handle", thread=1)  # 5
        await a.ok("post", group=group, handle=ann, text="Agreed.", thread=1)  # 6
        await b.ok("post", group=group, handle=bob, text="Not this topic", thread=2)  # 7
        unread = await b.ok("list_groups", handle=bob)

        mine_read = await a.ok("read_thread", group=group, handle=ann, thread=1)
        bobs_read = await b.ok("read_thread", group=group, handle=bob, thread=1)

        assert rows(mine_read) == [
            (1, "Which index?", True),
            (3, "A sparse one.", False),
            (4, "Same runtime", False),  # same principal as ann, another handle
            (5, "Same handle", False),  # same handle as ann, another principal
            (6, "Agreed.", True),
        ]
        assert [m["mine"] for m in bobs_read["messages"]] == [False, True, False, False, False]
        assert mine_read["next_after"] is None
        assert (mine_read["group"], mine_read["thread"], mine_read["status"]) == (group, 1, "open")
        assert mine_read["author"] == {"principal": "codex", "handle": ann}
        assert mine_read["created_at"].endswith("Z")
        assert not {"closed_by", "closed_at", "resolution"} & set(mine_read)
        assert {m["thread"] for m in mine_read["messages"]} == {1}

        # Reading moved no position: bob still has everything unread, and sees it again.
        assert await b.ok("list_groups", handle=bob) == unread
        assert [m["seq"] for m in (await b.ok("read_new", handle=bob))["messages"]] == [
            1,
            2,
            4,
            5,
            6,
        ]


async def test_a_closed_discussion_says_who_closed_it_and_how(shared_board, mode):
    group, ann, bob = unique("g"), unique("ann"), unique("bob")
    async with connect(shared_board, CODEX, mode) as a, connect(shared_board, CLAUDE, mode) as b:
        await a.ok("join", group=group, handle=ann)
        await b.ok("join", group=group, handle=bob)
        await a.ok("post", group=group, handle=ann, text="Which index?")
        await b.ok("post", group=group, handle=bob, text="A sparse one.", thread=1)
        await b.ok("close_thread", group=group, handle=bob, thread=1, resolution="Sparse index.")

        for_ann = await a.ok("read_thread", group=group, handle=ann, thread=1)
        for_bob = await b.ok("read_thread", group=group, handle=bob, thread=1)

    assert for_ann["status"] == "closed"
    assert for_ann["closed_by"] == {"principal": "claude-code", "handle": bob}
    assert for_ann["closed_at"].endswith("Z")
    assert for_ann["resolution"] == "Sparse index."
    closing = for_ann["messages"][-1]
    assert (closing["seq"], closing["kind"], closing["mine"]) == (3, "system", False)
    assert "Sparse index." in closing["text"]
    assert for_bob["messages"][-1]["mine"] is True  # the closing note is its closer's own post


async def test_only_the_first_post_of_a_discussion_can_be_read_as_one(shared_board, mode):
    group, other, ann = unique("g"), unique("g"), unique("ann")
    async with connect(shared_board, CODEX, mode) as a:
        for name in (group, other, "_status"):
            await a.ok("join", group=name, handle=ann)
        await a.ok("post", group=group, handle=ann, text="root")  # 1
        await a.ok("post", group=group, handle=ann, text="reply", thread=1)  # 2
        await a.ok("post", group=other, handle=ann, text="elsewhere")  # 1, in another group
        note = await a.ok("status", handle=ann, text=unique("note"))

        for name, seq in [(group, 2), (group, 999), (group, 0), (group, -3), (other, 2)]:
            assert await a.fails("read_thread", group=name, handle=ann, thread=seq) == (
                "NOT_A_THREAD"
            ), (name, seq)
        status_note = {"group": "_status", "handle": ann, "thread": note["seq"]}
        assert await a.fails("read_thread", **status_note) == "NOT_A_THREAD"


async def test_reading_a_discussion_needs_membership_whether_or_not_it_exists(shared_board, mode):
    group, ann, eve = unique("g"), unique("ann"), unique("eve")
    async with connect(shared_board, CODEX, mode) as a, connect(shared_board, GROK, mode) as e:
        await a.ok("join", group=group, handle=ann)
        await a.ok("post", group=group, handle=ann, text="private matters")
        await e.ok("join", group=group, handle=eve)
        await e.ok("read_thread", group=group, handle=eve, thread=1)
        await e.ok("leave", group=group, handle=eve)

        for seq in (1, 99):
            assert await e.fails("read_thread", group=group, handle=eve, thread=seq) == (
                "NOT_MEMBER"
            )
        assert await e.fails("read_thread", group=unique("g"), handle=eve, thread=1) == (
            "NOT_MEMBER"
        )


async def test_after_continues_from_a_position_and_refuses_one_that_is_not(shared_board, mode):
    group, ann = unique("g"), unique("ann")
    async with connect(shared_board, CODEX, mode) as a:
        await a.ok("join", group=group, handle=ann)
        await a.ok("post", group=group, handle=ann, text="root")  # 1
        await a.ok("post", group=group, handle=ann, text="two", thread=1)  # 2
        await a.ok("post", group=group, handle=ann, text="three", thread=1)  # 3

        whole = await a.ok("read_thread", group=group, handle=ann, thread=1)
        from_zero = await a.ok("read_thread", group=group, handle=ann, thread=1, after=0)
        tail = await a.ok("read_thread", group=group, handle=ann, thread=1, after=2)
        past_the_end = await a.ok("read_thread", group=group, handle=ann, thread=1, after=3)

        assert from_zero == whole
        assert [m["seq"] for m in tail["messages"]] == [3]
        assert tail["status"] == "open" and tail["author"] == whole["author"]
        assert past_the_end["messages"] == [] and past_the_end["next_after"] is None
        assert await a.fails("read_thread", group=group, handle=ann, thread=1, after=-1) == (
            "INVALID_ARGUMENT"
        )


async def test_a_long_discussion_comes_back_in_pages_with_every_message_once(shared_board):
    handle, name = unique("ann"), unique("g")
    store, ann, group = shared_board.store, Author(CODEX, Handle(handle)), GroupName(name)
    store.join(ann, group, max_groups=100)
    root = store.append(ann, group, Text("in 0")).seq
    mine = [root]
    for n in range(1, 201):
        mine.append(store.append(ann, group, Text(f"in {n}"), thread=root).seq)
        if n % 4 == 0:
            store.append(ann, group, Text(f"other {n}"))  # discussions of their own, in between

    pages: list[dict] = []
    async with connect(shared_board, CODEX) as a:
        await a.ok("join", group=name, handle=handle)
        arguments: dict = {"group": name, "handle": handle, "thread": root}
        while True:
            pages.append(await a.ok("read_thread", **arguments))
            if pages[-1]["next_after"] is None:
                break
            arguments["after"] = pages[-1]["next_after"]

    assert [len(page["messages"]) for page in pages] == [200, 1]
    assert [m["seq"] for page in pages for m in page["messages"]] == mine
    assert pages[0]["next_after"] == mine[199]


async def test_a_page_stops_before_its_response_would_overflow_6_mib(shared_board):
    """Quotes double in size at every JSON layer, so 60 posts of them would make one response far
    over 6 MiB. The page must stop early, and `next_after` carry on."""
    handle, name = unique("ann"), unique("g")
    store, ann, group = shared_board.store, Author(CODEX, Handle(handle)), GroupName(name)
    store.join(ann, group, max_groups=100)
    mentions = tuple(Handle(f"{'m' * 29}{i:03d}") for i in range(50))  # the most a post may carry
    quotes = Text('"' * 16384)
    root = store.append(ann, group, quotes, mentions=mentions).seq
    seqs = [root]
    for _ in range(59):
        seqs.append(store.append(ann, group, quotes, mentions=mentions, thread=root).seq)

    pages: list[dict] = []
    async with connect(shared_board, CODEX) as a:
        await a.ok("join", group=name, handle=handle)
        arguments: dict = {"group": name, "handle": handle, "thread": root}
        while True:
            pages.append(await a.ok("read_thread", **arguments))
            if pages[-1]["next_after"] is None:
                break
            arguments["after"] = pages[-1]["next_after"]

    for page in pages:  # the response, with a margin for one more layer of escaping
        rpc = {
            "result": {
                "content": [{"type": "text", "text": json.dumps(page)}],
                "structuredContent": page,
            }
        }
        assert len(json.dumps({"statusCode": 200, "body": json.dumps(rpc)})) < 6 * 1024 * 1024
    assert len(pages) > 1
    assert [m["seq"] for page in pages for m in page["messages"]] == seqs
