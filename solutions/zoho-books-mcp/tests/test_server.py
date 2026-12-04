import json

import httpx
import pytest
import respx
from mcp.client.client import Client

from zoho_books_mcp.server import build_server, load_manifest
from zoho_books_mcp.zoho import Config, ZohoClient, ZohoError

CONFIG = Config(
    client_id="cid",
    client_secret="secret",
    refresh_token="refresh",
    organization_id="123456",
    data_center="ca",
)
API = "https://www.zohoapis.ca/books/v3"
TOKEN_URL = "https://accounts.zohocloud.ca/oauth/v2/token"


def server_for(name: str):
    return build_server(load_manifest(name), lambda http: ZohoClient(CONFIG, http))


@pytest.fixture
def zoho():
    with respx.mock(assert_all_called=False) as mock:
        mock.post(TOKEN_URL).respond(json={"access_token": "tok", "expires_in": 3600})
        yield mock


async def test_lists_role_tools_with_safety_annotations():
    async with Client(server_for("controller")) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert len(tools) == 33
    assert tools["list_chart_of_accounts"].annotations.read_only_hint is True
    assert tools["delete_fixed_asset"].annotations.destructive_hint is True
    assert tools["mark_chart_of_account_inactive"].annotations.destructive_hint is not False
    assert "invoice" not in " ".join(tools)


async def test_refresh_token_and_secret_stay_out_of_the_token_url(zoho):
    zoho.get(f"{API}/organizations").respond(json={"code": 0, "organizations": []})
    async with Client(server_for("shared-reference")) as client:
        await client.call_tool("list_organizations", {})
    token_request = zoho.routes[0].calls.last.request
    assert not token_request.url.query
    assert b"refresh_token=refresh" in token_request.content


async def test_read_call_sends_org_token_and_path_and_returns_json(zoho):
    route = zoho.get(f"{API}/bankaccounts/42").respond(json={"code": 0, "bankaccount": {"account_id": "42"}})
    async with Client(server_for("bank-reconciliation")) as client:
        result = await client.call_tool("get_bank_account", {"account_id": "42"})
    assert not result.is_error
    assert result.structured_content["bankaccount"]["account_id"] == "42"
    request = route.calls.last.request
    assert request.url.params["organization_id"] == "123456"
    assert request.headers["authorization"] == "Zoho-oauthtoken tok"


async def test_organization_id_in_the_path_comes_from_config(zoho):
    route = zoho.get(f"{API}/organizations/123456").respond(json={"code": 0, "organization": {}})
    async with Client(server_for("shared-reference")) as client:
        result = await client.call_tool("get_organization", {})
    assert not result.is_error
    assert route.called


async def test_access_token_is_refreshed_once_across_calls(zoho):
    zoho.get(f"{API}/organizations").respond(json={"code": 0, "organizations": []})
    async with Client(server_for("shared-reference")) as client:
        await client.call_tool("list_organizations", {})
        await client.call_tool("list_organizations", {})
    assert zoho.routes[0].call_count == 1


async def test_json_body_is_sent_for_creates(zoho):
    route = zoho.post(f"{API}/bankaccounts/rules").respond(json={"code": 0, "rule": {}})
    body = {"rule_name": "Coffee", "target_account_id": "1", "apply_to": "withdrawals", "criteria_type": "and", "criterion": []}
    async with Client(server_for("bank-reconciliation")) as client:
        result = await client.call_tool("create_bank_account_rule", {"body": body})
    assert not result.is_error
    assert json.loads(route.calls.last.request.content) == body


async def test_zoho_error_code_becomes_tool_error(zoho):
    zoho.get(f"{API}/invoices/9").respond(status_code=404, json={"code": 1002, "message": "Invoice does not exist."})
    async with Client(server_for("sales-ledger")) as client:
        result = await client.call_tool("get_invoice", {"invoice_id": "9"})
    assert result.is_error
    assert "Invoice does not exist." in result.content[0].text


async def test_missing_required_argument_is_rejected_before_any_request(zoho):
    route = zoho.get(f"{API}/bankaccounts/42")
    async with Client(server_for("bank-reconciliation")) as client:
        result = await client.call_tool("get_bank_account", {})
    assert result.is_error
    assert not route.called


async def test_receipt_file_is_uploaded_as_multipart(zoho, tmp_path):
    receipt = tmp_path / "coffee.pdf"
    receipt.write_bytes(b"%PDF-1.4 receipt")
    route = zoho.post(f"{API}/expenses/77/receipt").respond(json={"code": 0, "message": "attached"})
    async with Client(server_for("purchase-ledger")) as client:
        result = await client.call_tool("create_expense_receipt", {"expense_id": "77", "receipt": str(receipt)})
    assert not result.is_error
    request = route.calls.last.request
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert b'name="receipt"; filename="coffee.pdf"' in request.content
    assert b"%PDF-1.4 receipt" in request.content


async def test_binary_response_is_returned_as_embedded_resource(zoho):
    zoho.get(f"{API}/expenses/77/receipt").respond(content=b"\x89PNG", headers={"content-type": "image/png"})
    async with Client(server_for("purchase-ledger")) as client:
        result = await client.call_tool("get_expense_receipt", {"expense_id": "77"})
    assert not result.is_error
    assert result.content[0].resource.mime_type == "image/png"


def test_config_rejects_unknown_data_center():
    env = {
        "ZOHO_CLIENT_ID": "a",
        "ZOHO_CLIENT_SECRET": "b",
        "ZOHO_REFRESH_TOKEN": "c",
        "ZOHO_ORGANIZATION_ID": "d",
        "ZOHO_DATA_CENTER": "us",
    }
    with pytest.raises(ZohoError, match="ZOHO_DATA_CENTER"):
        Config.from_env(env)


def test_config_names_every_missing_variable():
    with pytest.raises(ZohoError, match="ZOHO_CLIENT_ID.*ZOHO_DATA_CENTER"):
        Config.from_env({})
