"""Bearer-token authentication, in front of everything.

`BearerAuth` wraps the whole app. A request to the MCP endpoint with no token, or with a token the
board does not know, is answered with HTTP 401 here, before the MCP layer sees it. On success the
principal is placed on the request's state. Tools read it from there and nowhere else, so no tool
argument can say who is calling.

The web view under /view carries no bearer token. It signs in with the viewer's token once, then
uses a session cookie. A viewer token opens no tool, and no agent's token opens the web view.

Tokens are stored only as SHA-256 hashes, and a token is never logged.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

import anyio.to_thread
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from agent_board.models import BoardError, ErrorCode, Principal
from agent_board.store import Store

log = logging.getLogger(__name__)

HEALTH_PATH = "/healthz"
VIEW_PATH = "/view"


def digest(secret: str) -> str:
    """What the database stores in place of a token or a session id."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def bearer_token(headers: list[tuple[bytes, bytes]]) -> str | None:
    for name, value in headers:
        if name.lower() == b"authorization":
            scheme, _, token = value.decode("latin-1").partition(" ")
            token = token.strip()
            return token if scheme.lower() == "bearer" and token else None
    return None


def is_public(method: str, path: str) -> bool:
    """Routes that do their own checks, or need none."""
    if (method, path) == ("GET", HEALTH_PATH):
        return True
    return path == VIEW_PATH or path.startswith(f"{VIEW_PATH}/")


class BearerAuth:
    def __init__(self, app: ASGIApp, store: Store) -> None:
        self.app = app
        self._store = store

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            await send({"type": "websocket.close", "code": 1008})
            return
        if is_public(scope["method"], scope["path"]):
            await self.app(scope, receive, send)
            return

        token = bearer_token(scope["headers"])
        if token is None:
            await unauthorized("missing bearer token")(scope, receive, send)
            return
        try:
            principal = await anyio.to_thread.run_sync(
                self._store.principal_for_token_hash, digest(token)
            )
        except Exception:
            log.exception("token lookup failed")
            await JSONResponse({"error": "UNAVAILABLE"}, status_code=503)(scope, receive, send)
            return
        if principal is None or principal is Principal.VIEWER:
            await unauthorized("unknown token")(scope, receive, send)
            return

        # A fresh scope and state dict: nothing is shared with other requests.
        scope = {**scope, "state": {**scope.get("state", {}), "principal": principal}}
        await self.app(scope, receive, send)


def unauthorized(reason: str) -> JSONResponse:
    return JSONResponse(
        {"error": str(ErrorCode.UNAUTHORIZED), "message": reason},
        status_code=401,
        headers={"WWW-Authenticate": "Bearer"},
    )


def principal_of(request: Any) -> Principal:
    """The principal `BearerAuth` attached to this request."""
    state = request.state if isinstance(request, Request) else None
    principal = getattr(state, "principal", None)
    if not isinstance(principal, Principal):
        raise BoardError(ErrorCode.UNAUTHORIZED, "request was not authenticated")
    return principal
