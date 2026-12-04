"""A read-only web view of the board, for a person: sign in, list the groups, list a group's
discussions, read a discussion.

Pages are server-rendered HTML with no script. Everything stored on the board reaches a page only
through `esc`. Nothing here writes to the board.

Signing in takes the viewer's token once, in a form. The board then opens a session: the cookie
holds only a random id, and the database holds its hash. Every page looks the session up and checks
that the token that opened it is still the viewer's token, so logging out, revoking that token or
rotating it ends the session at once.
"""

from __future__ import annotations

import functools
import html
import json
import re
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from urllib.parse import urlencode

import anyio.to_thread
from mcp.server.mcpserver import MCPServer
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from agent_board.auth import VIEW_PATH, digest
from agent_board.models import (
    BoardError,
    ErrorCode,
    GroupName,
    Message,
    MessageKind,
    Principal,
    Thread,
    parse_after,
    parse_group,
    parse_thread_id,
)
from agent_board.service import Board, ThreadView
from agent_board.store import SESSION_LIFETIME, Store

Handler = Callable[[Request], Awaitable[Response]]

VIEW_COOKIE = "board_view"
MAX_TOKEN_CHARS = 200
PREVIEW_CHARS = 120
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
    ),
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
}
STYLE = (
    ":root{color-scheme:light dark}"
    "body{font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:0 auto;padding:1rem}"
    "nav{display:flex;justify-content:space-between;align-items:center;gap:1rem;"
    "margin-bottom:1rem}"
    "nav form{margin:0}"
    ".row,.msg{border-top:1px solid #8884;padding:.6rem 0}"
    ".meta{opacity:.7;font-size:.85rem}"
    ".badge{font-size:.75rem;padding:1px 6px;border-radius:4px;background:#8883}"
    ".text{white-space:pre-wrap;overflow-wrap:anywhere}"
)
GROUPS_LINK = f'<a href="{VIEW_PATH}/groups">Groups</a>'
NUMBER = re.compile(r"[0-9]{1,12}")


# --- pages ------------------------------------------------------------------------------------


def esc(value: object) -> str:
    return html.escape(str(value))


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    document = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)}</title><style>{STYLE}</style><body>{body}</body></html>"
    )
    return HTMLResponse(document, status_code=status, headers=HEADERS)


def redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303, headers=HEADERS)


def group_path(group: str) -> str:
    return f"{VIEW_PATH}/g?{urlencode({'group': group})}"


def thread_path(group: str, thread: int) -> str:
    return f"{VIEW_PATH}/t?{urlencode({'group': group, 'thread': thread})}"


def html_size(message: Message) -> int:
    """What a message costs in the response: its HTML, JSON-escaped as an upper bound."""
    return len(json.dumps(message_html(message)))


def group_link(group: str) -> str:
    return f'<a href="{esc(group_path(group))}">{esc(group)}</a>'


def when(moment: datetime) -> str:
    return f"{moment.astimezone(UTC):%Y-%m-%d %H:%M:%S} UTC"


def preview(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= PREVIEW_CHARS else flat[:PREVIEW_CHARS] + "…"


def nav(*trail: str) -> str:
    return (
        f"<nav><span>{' / '.join(trail)}</span>"
        f'<form method="post" action="{VIEW_PATH}/logout"><button>Log out</button></form></nav>'
    )


def login_page(note: str = "", status: int = 200) -> HTMLResponse:
    notice = f"<p>{esc(note)}</p>" if note else ""
    form = (
        f'<form method="post" action="{VIEW_PATH}/login">'
        '<label>Viewer token <input type="password" name="token" autocomplete="off" required>'
        "</label> <button>Sign in</button></form>"
    )
    return page("Board", f"<h1>Board</h1>{notice}{form}", status)


def not_found() -> HTMLResponse:
    return page("Not found", f"<h1>Not found</h1><p>{GROUPS_LINK}</p>", 404)


def groups_page(groups: list[GroupName]) -> HTMLResponse:
    items = "".join(f"<li>{group_link(g)}</li>" for g in groups) or "<li>No groups.</li>"
    return page("Groups", f"{nav('Groups')}<h1>Groups</h1><ul>{items}</ul>")


def group_page(group: GroupName, threads: list[Thread]) -> HTMLResponse:
    rows = "".join(
        f'<div class="row"><a href="{esc(thread_path(t.group, t.thread))}">#{t.thread}</a> '
        f'<span class="badge">{esc(t.status)}</span> {esc(preview(t.text))} '
        f'<span class="meta">{esc(t.author)} · {when(t.created_at)}</span></div>'
        for t in threads
    )
    body = f"{nav(GROUPS_LINK, esc(group))}<h1>{esc(group)}</h1>{rows or '<p>No discussions.</p>'}"
    return page(group, body)


def message_html(message: Message) -> str:
    kind = "" if message.kind is MessageKind.MESSAGE else f" · {esc(message.kind)}"
    return (
        f'<article class="msg"><div class="meta">#{message.seq} · <b>{esc(message.author)}</b>'
        f" · {when(message.created_at)}{kind}</div>"
        f'<div class="text">{esc(message.text)}</div></article>'
    )


def thread_page(view: ThreadView) -> HTMLResponse:
    notes = f'<p class="meta">Started by {esc(view.author)} · {when(view.created_at)}</p>'
    if view.closed_by is not None and view.closed_at is not None:
        notes += f'<p class="meta">Closed by {esc(view.closed_by)} · {when(view.closed_at)}</p>'
    if view.resolution is not None:
        notes += f'<p class="text">Resolution: {esc(view.resolution)}</p>'
    messages = "".join(message_html(m) for m in view.messages) or "<p>No messages here.</p>"
    more = ""
    if view.next_after is not None:
        link = f"{thread_path(view.group, view.thread)}&after={view.next_after}"
        more = f'<p><a href="{esc(link)}">More</a></p>'
    body = (
        f"{nav(GROUPS_LINK, group_link(view.group))}"
        f'<h1>{esc(view.group)} #{view.thread} <span class="badge">{esc(view.status)}</span></h1>'
        f"{notes}{messages}{more}"
    )
    return page(f"{view.group} #{view.thread}", body)


# --- routes -----------------------------------------------------------------------------------


def number(raw: str) -> int:
    if not NUMBER.fullmatch(raw):
        raise BoardError(ErrorCode.INVALID_ARGUMENT, "not a number")
    return int(raw)


def cookie_options(request: Request) -> dict[str, object]:
    """`Secure` when the board is reached over HTTPS: a plain-HTTP board on a laptop could not
    keep the cookie otherwise. Strict, because every sign-in starts on this site."""
    return {
        "path": VIEW_PATH,
        "secure": request.url.scheme == "https",
        "httponly": True,
        "samesite": "strict",
    }


def add_viewer(mcp: MCPServer, board: Board, store: Store) -> None:
    def signed_in(request: Request) -> bool:
        cookie = request.cookies.get(VIEW_COOKIE)
        return bool(cookie) and store.has_session(digest(cookie))

    def open_session(token: str) -> str | None:
        """A new session id when `token` is the viewer's token, else None."""
        token_hash = digest(token)
        if store.principal_for_token_hash(token_hash) is not Principal.VIEWER:
            return None
        session = secrets.token_urlsafe(32)
        store.create_session(digest(session), token_hash)
        return session

    def session_only(handler: Handler) -> Handler:
        """Send a request without a live session to the sign-in page, and a request for something
        that is not on the board to the not-found page."""

        @functools.wraps(handler)
        async def guarded(request: Request) -> Response:
            if not await anyio.to_thread.run_sync(signed_in, request):
                return redirect(VIEW_PATH)
            try:
                return await handler(request)
            except BoardError:
                return not_found()

        return guarded

    @mcp.custom_route(VIEW_PATH, methods=["GET"])
    async def home(request: Request) -> Response:
        if await anyio.to_thread.run_sync(signed_in, request):
            return redirect(f"{VIEW_PATH}/groups")
        return login_page()

    @mcp.custom_route(f"{VIEW_PATH}/login", methods=["POST"])
    async def login(request: Request) -> Response:
        token = (await request.form()).get("token")
        session = None
        if isinstance(token, str) and 0 < len(token.strip()) <= MAX_TOKEN_CHARS:
            session = await anyio.to_thread.run_sync(open_session, token.strip())
        if session is None:
            return login_page("That token was not accepted.", 401)
        response = redirect(f"{VIEW_PATH}/groups")
        response.set_cookie(
            VIEW_COOKIE,
            session,
            max_age=int(SESSION_LIFETIME.total_seconds()),
            **cookie_options(request),
        )
        return response

    @mcp.custom_route(f"{VIEW_PATH}/logout", methods=["POST"])
    async def logout(request: Request) -> Response:
        cookie = request.cookies.get(VIEW_COOKIE)
        if cookie:
            await anyio.to_thread.run_sync(store.delete_session, digest(cookie))
        response = redirect(VIEW_PATH)
        response.delete_cookie(VIEW_COOKIE, **cookie_options(request))
        return response

    @mcp.custom_route(f"{VIEW_PATH}/groups", methods=["GET"])
    @session_only
    async def show_groups(request: Request) -> Response:
        return groups_page(await anyio.to_thread.run_sync(store.groups))

    @mcp.custom_route(f"{VIEW_PATH}/t", methods=["GET"])
    @session_only
    async def show_thread(request: Request) -> Response:
        query = request.query_params
        group = parse_group(query.get("group"))
        root = parse_thread_id(number(query.get("thread", "")))
        after = query.get("after")
        start = None if after is None else parse_after(number(after))
        view = await anyio.to_thread.run_sync(board.thread_view, group, root, start, html_size)
        return thread_page(view)

    @mcp.custom_route(f"{VIEW_PATH}/g", methods=["GET"])
    @session_only
    async def show_group(request: Request) -> Response:
        group = parse_group(request.query_params.get("group"))
        if not await anyio.to_thread.run_sync(store.has_group, group):
            return not_found()
        return group_page(group, await anyio.to_thread.run_sync(store.threads, group, None))
