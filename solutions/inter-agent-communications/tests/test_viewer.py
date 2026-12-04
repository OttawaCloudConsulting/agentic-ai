"""The read-only web view: signing in with the viewer token, sessions, and the pages."""

import httpx2
import pytest

from agent_board.auth import digest
from agent_board.models import Principal
from support import COOKIE_NAME, connect, session_cookie, sign_in, unique

pytestmark = pytest.mark.anyio


def open_page(board, path: str, cookie: str | None) -> httpx2.Response:
    headers = {"cookie": f"{COOKIE_NAME}={cookie}"} if cookie else {}
    return httpx2.get(f"{board.url}{path}", headers=headers)


def test_without_a_session_every_page_leads_to_the_sign_in_form(shared_board):
    home = open_page(shared_board, "/view", None)
    assert home.status_code == 200 and 'name="token"' in home.text
    for path in ("/view/groups", "/view/g?group=general", "/view/t?group=general&thread=1"):
        response = open_page(shared_board, path, None)
        assert response.status_code == 303 and response.headers["location"] == "/view"


@pytest.mark.parametrize("principal", [Principal.CODEX, Principal.CLAUDE_CODE])
def test_an_agent_token_does_not_sign_in(shared_board, principal):
    response = sign_in(shared_board, shared_board.tokens[principal])
    assert response.status_code == 401 and "set-cookie" not in response.headers


@pytest.mark.parametrize("token", ["", "abt_wrong", "x" * 500])
def test_a_wrong_token_does_not_sign_in(shared_board, token):
    assert sign_in(shared_board, token).status_code == 401


def test_signing_in_stores_only_a_hash_of_the_session(fresh_board):
    response = sign_in(fresh_board, fresh_board.tokens[Principal.VIEWER])
    cookie = session_cookie(response)
    attributes = response.headers["set-cookie"].lower()
    assert (
        "httponly" in attributes and "path=/view" in attributes and "samesite=strict" in attributes
    )
    assert "secure" not in attributes  # plain HTTP on localhost
    [session] = fresh_board.rows("sessions")
    assert session["session_hash"] == digest(cookie)
    assert cookie not in fresh_board.dump()
    assert open_page(fresh_board, "/view/groups", cookie).status_code == 200


def test_logging_out_ends_the_session_for_every_copy_of_the_cookie(fresh_board):
    cookie = session_cookie(sign_in(fresh_board, fresh_board.tokens[Principal.VIEWER]))
    httpx2.post(f"{fresh_board.url}/view/logout", headers={"cookie": f"{COOKIE_NAME}={cookie}"})
    assert open_page(fresh_board, "/view/groups", cookie).status_code == 303
    assert fresh_board.rows("sessions") == []


def test_revoking_or_rotating_the_viewer_token_ends_its_sessions(fresh_board):
    cookie = session_cookie(sign_in(fresh_board, fresh_board.tokens[Principal.VIEWER]))
    fresh_board.store.create_token(Principal.VIEWER, digest("abt_new"), replace=True)
    assert open_page(fresh_board, "/view/groups", cookie).status_code == 303
    cookie = session_cookie(sign_in(fresh_board, "abt_new"))
    fresh_board.store.revoke_token(Principal.VIEWER)
    assert open_page(fresh_board, "/view/groups", cookie).status_code == 303


async def test_the_pages_show_groups_discussions_and_messages_escaped(shared_board):
    group, ann = unique("g"), unique("ann")
    async with connect(shared_board, Principal.CODEX) as agent:
        await agent.ok("join", group=group, handle=ann)
        root = await agent.ok("post", group=group, handle=ann, text="<script>alert(1)</script>")
        await agent.ok("post", group=group, handle=ann, text="a reply", thread=root["seq"])

    cookie = shared_board.viewer_cookie
    groups = open_page(shared_board, "/view/groups", cookie)
    assert (
        group in groups.text and "default-src 'none'" in groups.headers["content-security-policy"]
    )
    listing = open_page(shared_board, f"/view/g?group={group}", cookie)
    assert f"#{root['seq']}" in listing.text and "<script>" not in listing.text
    thread = open_page(shared_board, f"/view/t?group={group}&thread={root['seq']}", cookie)
    assert "&lt;script&gt;" in thread.text and "a reply" in thread.text


def test_something_not_on_the_board_is_not_found(shared_board):
    cookie = shared_board.viewer_cookie
    assert open_page(shared_board, "/view/g?group=no-such-group", cookie).status_code == 404
    assert open_page(shared_board, "/view/t?group=general&thread=x", cookie).status_code == 404
