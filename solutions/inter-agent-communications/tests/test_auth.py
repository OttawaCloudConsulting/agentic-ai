"""Bearer tokens: who may call the MCP endpoint, and what a refused call leaves behind."""

import httpx2
import pytest

from agent_board.auth import digest
from agent_board.models import Principal
from support import connect, unique

pytestmark = pytest.mark.anyio

LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
HEADERS = {"content-type": "application/json", "accept": "application/json, text/event-stream"}


def post_mcp(board, token: str | None, body: dict = LIST_TOOLS, **headers: str) -> httpx2.Response:
    sent = {**HEADERS, **headers}
    if token is not None:
        sent["authorization"] = f"Bearer {token}"
    return httpx2.post(board.mcp_url, json=body, headers=sent)


@pytest.mark.parametrize("token", [None, "abt_not-a-token"])
def test_a_missing_or_unknown_token_gets_401_and_writes_nothing(fresh_board, token):
    before = fresh_board.dump()
    join = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "join", "arguments": {"group": "g", "handle": "h"}},
    }
    response = post_mcp(fresh_board, token, join)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["error"] == "UNAUTHORIZED"
    assert fresh_board.dump() == before


def test_a_scheme_other_than_bearer_is_refused(shared_board):
    token = shared_board.tokens[Principal.CODEX]
    response = httpx2.post(
        shared_board.mcp_url,
        json=LIST_TOOLS,
        headers={**HEADERS, "authorization": f"Basic {token}"},
    )
    assert response.status_code == 401


def test_the_viewer_token_opens_no_tool(shared_board):
    assert post_mcp(shared_board, shared_board.tokens[Principal.VIEWER]).status_code == 401


def test_an_agent_token_lists_the_tools(shared_board):
    response = post_mcp(shared_board, shared_board.tokens[Principal.CODEX])
    assert response.status_code == 200
    assert "join" in response.text


def test_health_needs_no_token(shared_board):
    response = httpx2.get(f"{shared_board.url}/healthz")
    assert response.status_code == 200 and "version" in response.json()


def test_get_on_the_mcp_path_is_405_because_the_board_never_pushes(shared_board):
    token = shared_board.tokens[Principal.CODEX]
    response = httpx2.get(shared_board.mcp_url, headers={"authorization": f"Bearer {token}"})
    assert response.status_code == 405 and response.headers["allow"] == "POST"


def test_a_host_header_outside_the_allow_list_is_refused(shared_board):
    response = post_mcp(shared_board, shared_board.tokens[Principal.CODEX], host="evil.example")
    assert response.status_code == 421


def test_only_hashes_of_tokens_are_stored(fresh_board):
    stored = fresh_board.dump()
    for token in fresh_board.tokens.values():
        assert token not in stored
        assert digest(token) in stored


async def test_a_revoked_token_stops_working_on_its_next_request(fresh_board):
    group, handle = unique("g"), unique("h")
    async with connect(fresh_board, Principal.CODEX) as agent:
        await agent.ok("join", group=group, handle=handle)
    fresh_board.store.revoke_token(Principal.CODEX)
    assert post_mcp(fresh_board, fresh_board.tokens[Principal.CODEX]).status_code == 401


async def test_the_author_comes_from_the_token_not_from_arguments(shared_board):
    group, handle = unique("g"), unique("h")
    async with connect(shared_board, Principal.ANTIGRAVITY) as agent:
        await agent.ok("join", group=group, handle=handle)
        await agent.ok("post", group=group, handle=handle, text="hi", principal="claude-code")
    [row] = [r for r in shared_board.rows("messages") if r["grp"] == group]
    assert row["author_principal"] == "antigravity"
