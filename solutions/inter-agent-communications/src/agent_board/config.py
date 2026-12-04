"""Settings, from command-line options with environment variables as defaults."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

MCP_PATH = "/mcp"
LOCAL_HOSTS = ("127.0.0.1:*", "localhost:*", "[::1]:*")
DEFAULT_PORT = 8000


def default_db_path(env: Mapping[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    configured = env.get("AGENT_BOARD_DB")
    return Path(configured) if configured else Path.home() / ".agent-board" / "board.db"


def split_hosts(raw: str | None) -> tuple[str, ...]:
    return tuple(part.strip() for part in (raw or "").split(",") if part.strip())


@dataclass(frozen=True, slots=True, kw_only=True)
class Settings:
    db_path: Path
    # Host headers the MCP endpoint accepts (DNS-rebinding protection). Localhost always; add a
    # machine's LAN name or address to let agents on other machines in.
    allowed_hosts: tuple[str, ...] = LOCAL_HOSTS
    allowed_origins: tuple[str, ...] = ()
    log_level: str = "INFO"
