"""`agent-board token ...` and the `serve` command run as a real process."""

import contextlib
import io
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx2

from agent_board.auth import digest
from agent_board.cli import main, with_port
from agent_board.models import Principal
from agent_board.store import Store


def run(store: Store, *argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = main(list(argv), store=store, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def test_create_prints_the_token_once_and_stores_its_hash(fresh_store):
    code, out, err = run(fresh_store, "token", "create", "codex")
    token = out.strip()
    assert code == 0 and token.startswith("abt_") and "shown only once" in err
    assert fresh_store.principal_for_token_hash(digest(token)) is Principal.CODEX


def test_create_refuses_to_replace_a_token_without_rotate(fresh_store):
    first = run(fresh_store, "token", "create", "grok")[1].strip()
    code, out, err = run(fresh_store, "token", "create", "grok")
    assert code == 1 and out == "" and "--rotate" in err
    second = run(fresh_store, "token", "create", "grok", "--rotate")[1].strip()
    assert fresh_store.principal_for_token_hash(digest(first)) is None
    assert fresh_store.principal_for_token_hash(digest(second)) is Principal.GROK


def test_revoke_and_list(fresh_store):
    run(fresh_store, "token", "create", "viewer")
    assert run(fresh_store, "token", "list")[1].startswith("viewer\tcreated ")
    run(fresh_store, "token", "revoke", "viewer")
    code, out, err = run(fresh_store, "token", "list")
    assert code == 0 and out == "" and "No tokens yet" in err


def test_a_bare_allowed_host_matches_any_port():
    assert with_port("board.lan") == "board.lan:*"
    assert with_port("board.lan:8000") == "board.lan:8000"
    assert with_port("[fe80::1]") == "[fe80::1]:*"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


HEADERS = {"content-type": "application/json", "accept": "application/json, text/event-stream"}


def create_token(db: Path, principal: str) -> str:
    cli = [sys.executable, "-m", "agent_board.cli", "--db", str(db)]
    done = subprocess.run([*cli, "token", "create", principal], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def call(port: int, token: str, name: str, host: str | None = None, **arguments: object):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call"}
    body["params"] = {"name": name, "arguments": arguments}
    headers = {**HEADERS, "authorization": f"Bearer {token}"}
    if host is not None:
        headers["host"] = host
    return httpx2.post(f"http://127.0.0.1:{port}/mcp", json=body, headers=headers)


@contextlib.contextmanager
def serving(db: Path, port: int, *options: str) -> Iterator[None]:
    """`agent-board serve` as its own process, until the block ends."""
    cli = [sys.executable, "-m", "agent_board.cli", "--db", str(db)]
    server = subprocess.Popen(
        [*cli, "serve", "--port", str(port), *options],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                if httpx2.get(f"http://127.0.0.1:{port}/healthz").status_code == 200:
                    break
            except httpx2.TransportError:
                if time.monotonic() > deadline or server.poll() is not None:
                    server.kill()
                    raise AssertionError(server.stderr.read().decode()) from None
                time.sleep(0.1)
        yield
    finally:
        server.terminate()
        server.wait(10)


def test_serve_runs_from_the_command_line_and_keeps_messages_across_a_restart(tmp_path: Path):
    db, port = tmp_path / "board.db", free_port()
    token = create_token(db, "codex")
    with serving(db, port):
        assert call(port, token, "join", group="general", handle="ann").status_code == 200
        posted = call(port, token, "post", group="general", handle="ann", text="persisted")
        assert posted.status_code == 200
    with serving(db, port):
        reply = call(port, token, "read_thread", group="general", handle="ann", thread=1)
        assert reply.status_code == 200 and "persisted" in reply.text


def test_allow_host_lets_in_requests_addressed_to_that_name_and_no_other(tmp_path: Path):
    db, port = tmp_path / "board.db", free_port()
    token = create_token(db, "codex")
    with serving(db, port, "--allow-host", "board.lan"):
        named = call(port, token, "list_groups", host=f"board.lan:{port}", handle="ann")
        other = call(port, token, "list_groups", host=f"elsewhere.lan:{port}", handle="ann")
    assert named.status_code == 200
    assert other.status_code == 421
