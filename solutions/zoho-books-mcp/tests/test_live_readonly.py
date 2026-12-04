"""Read-only checks against a live Zoho Books organization.

Skipped unless ZOHO_LIVE_CREDENTIALS names a JSON file shaped like:

    {"data_center": "com", "organization_id": "...", "client_id": "...",
     "client_secret": "...", "refresh_tokens": {"<server>": "...", ...}}

Every call goes through `read`, which refuses any tool that is not a GET read.
"""

import json
import os

import httpx
import pytest
from mcp.client.client import Client

from zoho_books_mcp.server import build_server, load_manifest, server_names
from zoho_books_mcp.zoho import Config, ZohoClient, ZohoError

CREDENTIALS = os.environ.get("ZOHO_LIVE_CREDENTIALS")
pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not CREDENTIALS, reason="ZOHO_LIVE_CREDENTIALS is not set"),
]
MANIFESTS = {s: load_manifest(s) for s in server_names()}
SPECS = {(s, t["name"]): t for s, m in MANIFESTS.items() for t in m["tools"]}

# Tools that fail against the live API although the spec documents them.
KNOWN_DEFECTS = {
    "list_bank_account_match_filters": "Zoho requires an account_id query parameter the spec omits",
    "get_employee": "Zoho answers GET /employees/{employee_id} with HTTP 405",
}


def known_defect(server: str, tool: str):
    reason = KNOWN_DEFECTS.get(tool)
    marks = [pytest.mark.xfail(reason=reason, strict=True)] if reason else []
    return pytest.param(server, tool, marks=marks, id=f"{server}:{tool}")


NO_ARGUMENT_READS = [
    known_defect(s, t["name"])
    for s, m in MANIFESTS.items()
    for t in m["tools"]
    if t["operation_type"] == "read" and not t["input_schema"].get("required")
]

# get_bank_transaction only accepts banking-native transactions; expenses and
# journals listed under banking are read through their own modules.
BANKING_NATIVE = {"transaction_type": {"transfer_fund", "card_payment", "owner_drawings", "refund"}}

# (server, list tool, id field, read tool that takes that id, argument name[, record filter])
READS_BY_ID = [
    ("bank-reconciliation", "list_bank_accounts", "account_id", "get_bank_account", "account_id"),
    ("bank-reconciliation", "list_bank_accounts", "account_id", "list_bank_account_transactions", "account_id"),
    ("bank-reconciliation", "list_bank_transactions", "transaction_id", "get_bank_transaction", "bank_transaction_id", BANKING_NATIVE),
    ("controller", "list_chart_of_accounts", "account_id", "get_chart_of_account", "account_id"),
    ("controller", "list_fixed_assets", "fixed_asset_id", "get_fixed_asset", "fixed_asset_id"),
    ("projects-and-time", "list_projects", "project_id", "get_project", "project_id"),
    ("projects-and-time", "list_projects", "project_id", "list_project_tasks", "project_id"),
    ("projects-and-time", "list_tasks", "task_id", "get_task", "task_id"),
    ("projects-and-time", "list_time_entries", "time_entry_id", "get_time_entry", "time_entry_id"),
    ("purchase-ledger", "list_bills", "bill_id", "get_bill", "bill_id"),
    ("purchase-ledger", "list_expenses", "expense_id", "get_expense", "expense_id"),
    ("purchase-ledger", "list_vendor_payments", "payment_id", "get_vendor_payment", "payment_id"),
    ("purchase-ledger", "list_vendor_credits", "vendor_credit_id", "get_vendor_credit", "vendor_credit_id"),
    ("purchase-ledger", "list_employees", "employee_id", "get_employee", "employee_id"),
    ("sales-ledger", "list_invoices", "invoice_id", "get_invoice", "invoice_id"),
    ("sales-ledger", "list_invoices", "invoice_id", "list_invoice_payments", "invoice_id"),
    ("sales-ledger", "list_credit_notes", "creditnote_id", "get_credit_note", "creditnote_id"),
    ("sales-ledger", "list_customer_payments", "payment_id", "get_customer_payment", "payment_id"),
    ("shared-reference", "list_contacts", "contact_id", "get_contact", "contact_id"),
    ("shared-reference", "list_taxes", "tax_id", "get_tax", "tax_id"),
    ("shared-reference", "list_currencies", "currency_id", "get_currency", "currency_id"),
    ("shared-reference", "list_users", "user_id", "get_user", "user_id"),
]

# (server whose token is used, server that owns the tool, tool outside the token's scopes)
OUT_OF_SCOPE = [
    ("shared-reference", "sales-ledger", "list_invoices"),
    ("controller", "bank-reconciliation", "list_bank_accounts"),
    ("bank-reconciliation", "purchase-ledger", "list_bills"),
    ("purchase-ledger", "projects-and-time", "list_projects"),
]


def config(server: str) -> Config:
    c = json.loads(open(CREDENTIALS).read())
    return Config(
        client_id=c["client_id"],
        client_secret=c["client_secret"],
        refresh_token=c["refresh_tokens"][server],
        organization_id=c["organization_id"],
        data_center=c["data_center"],
    )


class CachedTokenClient(ZohoClient):
    """Shares one access token per refresh token across tests, to stay under Zoho's token rate limit."""

    tokens: dict[str, tuple[str, float]] = {}

    async def _access_token(self) -> str:
        cached = self.tokens.get(self.config.refresh_token)
        if cached:
            self._token, self._expires_at = cached
        token = await super()._access_token()
        self.tokens[self.config.refresh_token] = (self._token, self._expires_at)
        return token


@pytest.fixture
async def clients():
    async def open_session(server):
        cfg = config(server)
        return Client(build_server(MANIFESTS[server], lambda http: CachedTokenClient(cfg, http)))

    yield open_session


async def read(clients, server: str, tool: str, arguments: dict | None = None):
    spec = SPECS[(server, tool)]
    assert spec["operation_type"] == "read" and spec["method"] == "GET", f"{tool} is not a read"
    async with await clients(server) as client:
        result = await client.call_tool(tool, arguments or {})
    assert not result.is_error, result.content[0].text
    return result


def first_record(payload: dict, where: dict | None = None) -> dict | None:
    for value in payload.values():
        if isinstance(value, list):
            return next((r for r in value if all(r.get(k) in v for k, v in (where or {}).items())), None)
    return None


@pytest.mark.parametrize(("server", "tool"), NO_ARGUMENT_READS)
async def test_read_without_arguments_succeeds(clients, server, tool):
    await read(clients, server, tool)


@pytest.mark.parametrize(
    ("server", "list_tool", "field", "tool", "argument", "where"),
    [pytest.param(*r[:5], r[5] if len(r) > 5 else None, marks=known_defect(r[0], r[3]).marks, id=f"{r[0]}:{r[3]}") for r in READS_BY_ID],
)
async def test_read_by_id_succeeds_for_a_listed_record(clients, server, list_tool, field, tool, argument, where):
    record = first_record((await read(clients, server, list_tool)).structured_content, where)
    if record is None:
        pytest.skip(f"{list_tool} returned no matching records")
    result = await read(clients, server, tool, {argument: record[field]})
    if tool.startswith("get_"):
        assert str(record[field]) in json.dumps(result.structured_content)


async def test_get_organization_returns_the_configured_organization(clients):
    result = await read(clients, "shared-reference", "get_organization")
    assert result.structured_content["organization"]["organization_id"] == config("shared-reference").organization_id


@pytest.mark.parametrize(("token_server", "owner", "tool"), OUT_OF_SCOPE, ids=[f"{t[0]}-token:{t[2]}" for t in OUT_OF_SCOPE])
async def test_token_cannot_read_outside_its_scopes(token_server, owner, tool):
    spec = SPECS[(owner, tool)]
    assert spec["method"] == "GET"
    async with httpx.AsyncClient(timeout=60) as http:
        with pytest.raises(ZohoError, match="(?i)not authorized|scope|unauthori"):
            await CachedTokenClient(config(token_server), http).call(spec, {})
