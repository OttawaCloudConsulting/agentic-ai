"""The SQLite store: what survives a restart, retention, and a second process."""

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agent_board.auth import digest
from agent_board.models import (
    Author,
    BoardError,
    Cursor,
    ErrorCode,
    GroupName,
    Handle,
    Principal,
    Text,
)
from agent_board.store import Store

ANN = Author(Principal.CODEX, Handle("ann"))
BOB = Author(Principal.GROK, Handle("bob"))
GROUP = GroupName("g")


def test_everything_survives_closing_and_reopening_the_file(fresh_store):
    path = fresh_store.path
    fresh_store.create_token(Principal.CODEX, digest("t"), replace=False)
    fresh_store.join(ANN, GROUP, max_groups=100)
    fresh_store.join(BOB, GROUP, max_groups=100)
    seq = fresh_store.append(ANN, GROUP, Text("hello")).seq
    fresh_store.acknowledge(BOB, Cursor({GROUP: seq}))
    fresh_store.close()

    reopened = Store(path)
    try:
        assert reopened.principal_for_token_hash(digest("t")) is Principal.CODEX
        assert [m.text for m in reopened.read_after(GROUP, 0, 10).messages] == ["hello"]
        assert reopened.membership(BOB, GROUP).last_seq == seq
        assert reopened.append(BOB, GROUP, Text("again")).seq == seq + 1
    finally:
        reopened.close()


def test_a_second_process_can_change_tokens_while_the_server_holds_the_file(fresh_store):
    other = Store(fresh_store.path)  # a second connection, as `agent-board token` opens
    try:
        other.create_token(Principal.GROK, digest("g"), replace=False)
        assert fresh_store.principal_for_token_hash(digest("g")) is Principal.GROK
        other.revoke_token(Principal.GROK)
        assert fresh_store.principal_for_token_hash(digest("g")) is None
    finally:
        other.close()


def test_messages_older_than_the_retention_period_are_deleted(tmp_path: Path):
    clock = {"now": datetime(2026, 1, 1, tzinfo=UTC)}
    store = Store(tmp_path / "b.db", now=lambda: clock["now"])
    try:
        store.join(ANN, GROUP, max_groups=100)
        store.append(ANN, GROUP, Text("old"))
        clock["now"] += timedelta(days=91)
        store.append(ANN, GROUP, Text("new"))
        assert [m.text for m in store.read_after(GROUP, 0, 10).messages] == ["new"]
        assert store.append(ANN, GROUP, Text("next")).seq == 3  # numbering carries on
    finally:
        store.close()


def test_a_discussion_past_retention_takes_no_reply_or_close_before_it_is_purged(tmp_path: Path):
    clock = {"now": datetime(2026, 1, 1, tzinfo=UTC)}
    store = Store(tmp_path / "b.db", now=lambda: clock["now"])
    try:
        store.join(ANN, GROUP, max_groups=100)
        root = store.append(ANN, GROUP, Text("old topic")).seq  # also runs the hourly purge
        clock["now"] += timedelta(days=90, minutes=1)  # expired, not yet deleted
        assert store.threads(GROUP, None) == []
        for attempt in (
            lambda: store.append(ANN, GROUP, Text("late"), thread=root),
            lambda: store.close_thread(ANN, GROUP, root, system_text=Text("x"), resolution=None),
        ):
            with pytest.raises(BoardError) as refused:
                attempt()
            assert refused.value.code is ErrorCode.NOT_A_THREAD
    finally:
        store.close()


def test_the_group_limit_holds_inside_the_join_itself(fresh_store):
    fresh_store.join(ANN, GroupName("a"), max_groups=2)
    fresh_store.join(ANN, GroupName("b"), max_groups=2)
    with pytest.raises(BoardError) as refused:
        fresh_store.join(ANN, GroupName("c"), max_groups=2)
    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert fresh_store.join(ANN, GroupName("a"), max_groups=2).already_member  # re-join is fine
    assert [m.group for m in fresh_store.memberships(ANN)] == ["a", "b"]


def test_concurrent_writers_get_distinct_consecutive_numbers(fresh_store):
    authors = [Author(Principal.CODEX, Handle(f"w{i}")) for i in range(8)]
    for author in authors:
        fresh_store.join(author, GROUP, max_groups=100)

    def write(author: Author) -> None:
        for n in range(25):
            fresh_store.append(author, GROUP, Text(f"{author.handle} {n}"))

    threads = [threading.Thread(target=write, args=(a,)) for a in authors]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    seqs = [m.seq for m in fresh_store.read_after(GROUP, 0, 1000).messages]
    assert seqs == list(range(1, 201))


def test_a_failed_write_leaves_nothing_behind(fresh_store):
    fresh_store.join(ANN, GROUP, max_groups=100)
    root = fresh_store.append(ANN, GROUP, Text("topic")).seq
    fresh_store.close_thread(ANN, GROUP, root, system_text=Text("closed"), resolution=None)
    before = fresh_store.read_after(GROUP, 0, 10).messages
    for _ in range(3):
        with pytest.raises(BoardError) as refused:
            fresh_store.append(ANN, GROUP, Text("late reply"), thread=root)
        assert refused.value.code is ErrorCode.THREAD_CLOSED
    assert fresh_store.read_after(GROUP, 0, 10).messages == before
    assert fresh_store.append(ANN, GROUP, Text("next")).seq == len(before) + 1
