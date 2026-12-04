from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

ACCOUNTS_HOSTS = {
    "com": "accounts.zoho.com",
    "eu": "accounts.zoho.eu",
    "in": "accounts.zoho.in",
    "com.au": "accounts.zoho.com.au",
    "jp": "accounts.zoho.jp",
    "ca": "accounts.zohocloud.ca",
    "sa": "accounts.zoho.sa",
    "ae": "accounts.zoho.ae",
}


class ZohoError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    client_id: str
    client_secret: str
    refresh_token: str
    organization_id: str
    data_center: str

    @property
    def accounts_url(self) -> str:
        return f"https://{ACCOUNTS_HOSTS[self.data_center]}"

    @property
    def api_url(self) -> str:
        return f"https://www.zohoapis.{self.data_center}/books/v3"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Config:
        env = os.environ if env is None else env
        names = {
            "client_id": "ZOHO_CLIENT_ID",
            "client_secret": "ZOHO_CLIENT_SECRET",
            "refresh_token": "ZOHO_REFRESH_TOKEN",
            "organization_id": "ZOHO_ORGANIZATION_ID",
            "data_center": "ZOHO_DATA_CENTER",
        }
        missing = [var for var in names.values() if not env.get(var)]
        if missing:
            raise ZohoError(f"missing environment variables: {', '.join(missing)}")
        config = cls(**{field: env[var] for field, var in names.items()})
        if config.data_center not in ACCOUNTS_HOSTS:
            raise ZohoError(
                f"ZOHO_DATA_CENTER={config.data_center!r} is not one of {sorted(ACCOUNTS_HOSTS)}"
            )
        return config


@dataclass(frozen=True)
class Response:
    content_type: str
    json: Any = None
    data: bytes = b""


class ZohoClient:
    def __init__(self, config: Config, http: httpx.AsyncClient):
        self.config = config
        self.http = http
        self._token: str | None = None
        self._expires_at = 0.0

    async def _access_token(self) -> str:
        if self._token and time.monotonic() < self._expires_at:
            return self._token
        r = await self.http.post(
            f"{self.config.accounts_url}/oauth/v2/token",
            data={
                "refresh_token": self.config.refresh_token,
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
                "grant_type": "refresh_token",
            },
        )
        payload = r.json()
        if r.status_code != 200 or "access_token" not in payload:
            raise ZohoError(f"token refresh failed: {payload.get('error', r.status_code)}")
        self._token = payload["access_token"]
        self._expires_at = time.monotonic() + int(payload.get("expires_in", 3600)) - 60
        return self._token

    async def call(self, tool: dict, arguments: dict[str, Any]) -> Response:
        path = tool["path"].replace("{organization_id}", quote(self.config.organization_id, safe=""))
        query: dict[str, Any] = {"organization_id": self.config.organization_id}
        form: dict[str, str] = {}
        files: dict[str, tuple[str, bytes]] = {}
        body = None

        for arg in tool["arguments"]:
            if arg["name"] not in arguments:
                continue
            value = arguments[arg["name"]]
            wire, location = arg["wire"], arg["in"]
            if location == "path":
                path = path.replace("{" + wire + "}", quote(str(value), safe=""))
            elif location == "query":
                query[wire] = str(value).lower() if isinstance(value, bool) else value
            elif location == "form":
                form[wire] = str(value)
            elif location == "file":
                file_path = Path(value).expanduser()
                files[wire] = (file_path.name, file_path.read_bytes())
            elif location == "body":
                body = value

        request: dict[str, Any] = {"params": query}
        if files:
            if body is not None:
                form["JSONString"] = json.dumps(body)
            request.update(data=form, files=files)
        elif form:
            request["data"] = form
        elif body is not None:
            request["json"] = body

        headers = {"Authorization": f"Zoho-oauthtoken {await self._access_token()}"}
        r = await self.http.request(tool["method"], self.config.api_url + path, headers=headers, **request)

        content_type = r.headers.get("content-type", "").split(";")[0].strip()
        if content_type == "application/json":
            payload = r.json()
            if r.status_code >= 400 or payload.get("code", 0) != 0:
                raise ZohoError(f"Zoho Books error {payload.get('code')}: {payload.get('message')} (HTTP {r.status_code})")
            return Response(content_type, json=payload)
        if r.status_code >= 400:
            raise ZohoError(f"Zoho Books HTTP {r.status_code}: {r.text[:500]}")
        return Response(content_type, data=r.content)
