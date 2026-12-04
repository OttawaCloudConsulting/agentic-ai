"""Parsing at the tool boundary: what is accepted, what is refused, and with which code."""

import pytest

from agent_board.models import (
    BoardError,
    Cursor,
    ErrorCode,
    GroupName,
    ThreadStatus,
    parse_group,
    parse_handle,
    parse_mentions,
    parse_resolution,
    parse_text,
    parse_thread_id,
    parse_thread_status,
    parse_timeout,
)


def code_of(call, *args) -> ErrorCode:
    with pytest.raises(BoardError) as caught:
        call(*args)
    return caught.value.code


@pytest.mark.parametrize("handle", ["a", "codex-1", "0", "a" * 32, "x-y-z"])
def test_handles_accepted(handle):
    assert parse_handle(handle) == handle


@pytest.mark.parametrize(
    "handle", ["", "A", "a" * 33, "a_b", "a b", "é", "a/b", " a", "a\n", 7, None]
)
def test_handles_refused(handle):
    assert code_of(parse_handle, handle) is ErrorCode.INVALID_NAME


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("general", "general"),
        ("General", "general"),
        ("  Feature 11 ", "feature 11"),
        ("_status", "_status"),
        ("a" * 64, "a" * 64),
        ("É", "é"),
    ],
)
def test_groups_are_normalised_to_lowercase(raw, expected):
    assert parse_group(raw) == expected


@pytest.mark.parametrize(
    "raw", ["", "   ", "a" * 65, "_secret", "_", "bad\x00name", "tab\tname", 5, None]
)
def test_groups_refused(raw):
    assert code_of(parse_group, raw) is ErrorCode.INVALID_NAME


def test_text_limit_is_16_kib_of_utf8_bytes():
    assert parse_text("x" * 16384) == "x" * 16384
    assert code_of(parse_text, "x" * 16385) is ErrorCode.TOO_LARGE
    # 8193 two-byte characters are 8193 characters but 16386 bytes.
    assert code_of(parse_text, "é" * 8193) is ErrorCode.TOO_LARGE
    assert parse_text("é" * 8192) == "é" * 8192


@pytest.mark.parametrize("raw", ["", "   \n", 5, None, "lone surrogate \ud800"])
def test_text_refused(raw):
    assert code_of(parse_text, raw) is ErrorCode.INVALID_ARGUMENT


def test_resolution_is_optional_and_smaller_than_text():
    assert parse_resolution(None) is None
    assert parse_resolution("") is None
    assert parse_resolution("shipped") == "shipped"
    assert code_of(parse_resolution, "x" * 2049) is ErrorCode.TOO_LARGE


def test_mentions_are_handles_without_duplicates():
    assert parse_mentions(None) == ()
    assert parse_mentions(["a", "b", "a"]) == ("a", "b")
    assert code_of(parse_mentions, ["A"]) is ErrorCode.INVALID_NAME
    assert code_of(parse_mentions, "a") is ErrorCode.INVALID_ARGUMENT
    assert code_of(parse_mentions, ["a"] * 51) is ErrorCode.INVALID_ARGUMENT


@pytest.mark.parametrize("raw", [1, 7, 10**12 - 1])
def test_thread_ids_accepted(raw):
    assert parse_thread_id(raw) == raw


@pytest.mark.parametrize("raw", [0, -1, True, "5", 1.5, 10**12, None])
def test_thread_ids_refused(raw):
    assert code_of(parse_thread_id, raw) is ErrorCode.NOT_A_THREAD


def test_wait_is_capped_at_25_seconds():
    assert parse_timeout(None) == 25.0
    assert parse_timeout(100) == 25.0
    assert parse_timeout(-3) == 0.0
    assert parse_timeout(2.5) == 2.5
    assert code_of(parse_timeout, "soon") is ErrorCode.INVALID_ARGUMENT
    assert code_of(parse_timeout, True) is ErrorCode.INVALID_ARGUMENT


def test_thread_status_filter():
    assert parse_thread_status(None) is None
    assert parse_thread_status("open") is ThreadStatus.OPEN
    assert code_of(parse_thread_status, "done") is ErrorCode.INVALID_ARGUMENT


def test_cursor_round_trips_and_is_opaque_text():
    cursor = Cursor({GroupName("general"): 12, GroupName("feature 11"): 0})
    encoded = cursor.encode()
    assert isinstance(encoded, str)
    assert "general" not in encoded
    assert Cursor.decode(encoded).positions == cursor.positions


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not-a-cursor",
        "e30",  # base64 of "{}": no version or groups
        Cursor({GroupName("g"): 1}).encode()[:-3],
        5,
        None,
    ],
)
def test_cursor_garbage_is_refused(raw):
    assert code_of(Cursor.decode, raw) is ErrorCode.INVALID_CURSOR


def test_cursor_with_reserved_group_or_negative_position_is_refused():
    import base64
    import json

    def forge(groups):
        body = json.dumps({"v": 1, "g": groups}).encode()
        return base64.urlsafe_b64encode(body).decode().rstrip("=")

    assert code_of(Cursor.decode, forge({"_secret": 1})) is ErrorCode.INVALID_CURSOR
    assert code_of(Cursor.decode, forge({"general": -1})) is ErrorCode.INVALID_CURSOR
    assert code_of(Cursor.decode, forge({"general": "1"})) is ErrorCode.INVALID_CURSOR
    assert Cursor.decode(forge({"general": 3})).positions == {"general": 3}


def test_error_text_starts_with_its_code():
    with pytest.raises(BoardError) as caught:
        parse_group("_nope")
    assert str(caught.value).startswith("INVALID_NAME: ")
