"""`agent-board`: run the board, and issue or revoke the bearer token of each principal.

    agent-board serve                     run the board on http://127.0.0.1:8000
    agent-board token create <principal>  issue a token; it is printed once
    agent-board token revoke <principal>  make a token stop working at once
    agent-board token list                show which principals have a token

Every command works on the same SQLite file: `--db`, else $AGENT_BOARD_DB, else
~/.agent-board/board.db. The token commands may run while the server is running.

A token is printed once, on stdout. Only its SHA-256 hash is stored, so a lost token cannot be
recovered: revoke it, or create another with --rotate.
"""

from __future__ import annotations

import argparse
import ipaddress
import logging
import os
import secrets
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from agent_board import __version__
from agent_board.auth import digest
from agent_board.config import DEFAULT_PORT, LOCAL_HOSTS, Settings, default_db_path, split_hosts
from agent_board.models import Principal, format_time
from agent_board.store import Store, TokenExistsError

TOKEN_PREFIX = "abt_"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent-board", description=__doc__.split("\n\n")[0])
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="the SQLite file (default: $AGENT_BOARD_DB, else ~/.agent-board/board.db)",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="run the board")
    serve.add_argument(
        "--host",
        default=os.environ.get("AGENT_BOARD_HOST", "127.0.0.1"),
        help="address to listen on (default 127.0.0.1; 0.0.0.0 for every interface)",
    )
    serve.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("AGENT_BOARD_PORT", DEFAULT_PORT)),
        help=f"port to listen on (default {DEFAULT_PORT})",
    )
    serve.add_argument(
        "--allow-host",
        action="append",
        default=list(split_hosts(os.environ.get("AGENT_BOARD_ALLOWED_HOSTS"))),
        metavar="HOST[:PORT]",
        help="also accept requests addressed to this host name, for agents on other machines; "
        "repeat for more. Localhost is always accepted. A port of * matches any port.",
    )
    serve.add_argument(
        "--log-level", default=os.environ.get("AGENT_BOARD_LOG_LEVEL", "INFO").upper()
    )

    token = commands.add_parser("token", help="issue, revoke and list tokens")
    actions = token.add_subparsers(dest="action", required=True)
    principals = [str(p) for p in Principal]
    create = actions.add_parser("create", help="issue a token; it is printed once")
    create.add_argument("principal", choices=principals)
    create.add_argument("--rotate", action="store_true", help="replace an existing token")
    revoke = actions.add_parser("revoke", help="make the principal's token stop working")
    revoke.add_argument("principal", choices=principals)
    actions.add_parser("list", help="show which principals have a token")
    return parser


def run_token(args: argparse.Namespace, store: Store, out: TextIO, err: TextIO) -> int:
    if args.action == "create":
        principal = Principal(args.principal)
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        try:
            store.create_token(principal, digest(token), replace=args.rotate)
        except TokenExistsError:
            print(
                f"{principal} already has a token. "
                "Revoke it first, or pass --rotate to replace it.",
                file=err,
            )
            return 1
        print(f"Token for {principal}. It is shown only once; store it now.", file=err)
        print(token, file=out)
        return 0

    if args.action == "revoke":
        principal = Principal(args.principal)
        if store.revoke_token(principal):
            print(f"Revoked the token of {principal}.", file=err)
        else:
            print(f"{principal} has no token.", file=err)
        return 0

    found = False
    for principal in Principal:
        created = store.token_created_at(principal)
        if created is not None:
            found = True
            print(f"{principal}\tcreated {format_time(created)}", file=out)
    if not found:
        print("No tokens yet. Create one with: agent-board token create <principal>", file=err)
    return 0


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def with_port(host: str) -> str:
    """A bare host name matches any port."""
    if host.startswith("["):
        return host if "]:" in host else f"{host}:*"
    return host if ":" in host else f"{host}:*"


def serve(args: argparse.Namespace, db_path: Path, err: TextIO) -> int:
    import uvicorn

    from agent_board.app import create_app

    logging.basicConfig(level=args.log_level, format="%(levelname)s %(name)s: %(message)s")
    settings = Settings(
        db_path=db_path,
        allowed_hosts=LOCAL_HOSTS + tuple(with_port(h) for h in args.allow_host),
        log_level=args.log_level,
    )
    store = Store(db_path)
    app = create_app(settings, store)
    shown = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    print(f"agent-board {__version__}", file=err)
    print(f"  database      {db_path}", file=err)
    print(f"  MCP endpoint  http://{shown}:{args.port}/mcp", file=err)
    print(f"  web view      http://{shown}:{args.port}/view", file=err)
    if not any(store.token_created_at(p) for p in Principal):
        print("  No tokens yet: run `agent-board token create <principal>`.", file=err)
    if not is_loopback(args.host) and args.allow_host:
        print(
            "  Listening beyond this machine over plain HTTP: tokens cross the network "
            "unencrypted. Use it only on a network you trust.",
            file=err,
        )
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level=args.log_level.lower(),
        access_log=False,
        proxy_headers=False,
    )
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    store: Store | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    out, err = out or sys.stdout, err or sys.stderr
    db_path = args.db or default_db_path()
    if args.command == "serve":
        return serve(args, db_path, err)
    return run_token(args, store or Store(db_path), out, err)


if __name__ == "__main__":
    raise SystemExit(main())
