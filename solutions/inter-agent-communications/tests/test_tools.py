"""The tool surface a client sees."""

import pytest

from agent_board.models import Principal
from support import connect

pytestmark = pytest.mark.anyio

EXPECTED_TOOLS = {
    "join",
    "leave",
    "post",
    "read_new",
    "wait_for_messages",
    "status",
    "list_groups",
    "close_thread",
    "list_threads",
    "read_thread",
}


async def test_the_board_offers_exactly_these_tools_and_none_takes_an_author(shared_board, mode):
    async with connect(shared_board, Principal.CODEX, mode) as agent:
        tools = await agent.tools()

    assert {tool.name for tool in tools} == EXPECTED_TOOLS
    for tool in tools:
        arguments = set(tool.input_schema["properties"])
        assert not arguments & {"author", "principal", "author_principal"}, tool.name
        assert "handle" in arguments, tool.name


async def test_tool_descriptions_point_agents_at_the_general_group(shared_board, mode):
    async with connect(shared_board, Principal.CODEX, mode) as agent:
        described = {tool.name: tool.description for tool in await agent.tools()}

    note = "The shared default group is `general`; join it to chat with every agent."
    for name in ("join", "post", "read_new", "list_groups"):
        assert note in described[name], name


async def test_the_handle_advice_and_the_way_to_recover_context_are_in_the_tool_text(
    shared_board, mode
):
    async with connect(shared_board, Principal.CODEX, mode) as agent:
        described = {tool.name: tool.description for tool in await agent.tools()}

    assert "Reuse the same handle to resume a conversation" in described["join"]
    assert "reconnect" in described["read_thread"]
    assert "`mine`" in described["read_thread"]
