from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SPEC_DIR = ROOT / "docs/source/openapi"
CHECKLIST = ROOT / "docs/source/api-capabilities-checklist.csv"
OUT_DIR = ROOT / "src/zoho_books_mcp/manifests"

SERVERS = {
    "bank-reconciliation": {
        "title": "Zoho Books: Bank reconciliation",
        "modules": ["Bank Accounts", "Bank Rules", "Bank Transactions"],
        "expected": 56,
        "instructions": (
            "Keeps every bank and credit card account accurate and fully categorized. "
            "Check feed freshness, match uncategorized transactions to existing records before "
            "categorizing, propose bank rules for repeating patterns, and set aside anything "
            "ambiguous for a person with the reason."
        ),
    },
    "purchase-ledger": {
        "title": "Zoho Books: Purchase ledger (AP)",
        "modules": ["Expenses", "Bills", "Vendor Payments", "Vendor Credits", "Journals"],
        "expected": 22,
        "instructions": (
            "Makes sure every purchase has its supporting document and is recorded against the "
            "right supplier. Attach receipts to the expense, bill or journal a transaction became, "
            "and report categorized transactions that still lack a document."
        ),
    },
    "sales-ledger": {
        "title": "Zoho Books: Sales ledger (AR)",
        "modules": ["Invoices", "Credit Notes", "Customer Payments", "Contact Persons"],
        "expected": 82,
        "instructions": (
            "Takes each sale from invoice to cash: issue and send invoices, chase overdue ones, "
            "apply or refund credit notes, and confirm each customer payment landed on the right invoice."
        ),
    },
    "projects-and-time": {
        "title": "Zoho Books: Projects and time",
        "modules": ["Projects", "Tasks", "Time Entries"],
        "expected": 46,
        "instructions": (
            "Ties work, time and cost to projects: set up projects and tasks, log and review time, "
            "and prepare reviewed time for billing."
        ),
    },
    "controller": {
        "title": "Zoho Books: Controller",
        "modules": [
            "Chart of Accounts",
            "Fixed Assets",
            "Opening Balance",
            "Transaction Locking",
            "Integration",
        ],
        "expected": 33,
        "instructions": (
            "Looks after the structure of the books: chart of accounts, fixed assets and "
            "depreciation, opening balances, and period lock status (read only), and brings CRM "
            "records across when needed."
        ),
    },
    "shared-reference": {
        "title": "Zoho Books: Shared reference",
        "modules": ["Organizations", "Users", "Contacts", "Taxes", "Currency"],
        "expected": 13,
        "instructions": (
            "Answers who, what and when for every other role: the organization and its fiscal year, "
            "users, customers and vendors, tax rates and currencies."
        ),
    },
}

UNTAGGED_OPERATION_TYPES = {
    "get_credit_note_document": "read",
    "get_expense_receipt": "read",
    "get_invoice_document_details": "read",
    "create_expense_receipt": "create",
}

# Checklist operations left out because the live API rejects them as documented.
UNSUPPORTED_OPERATIONS = {
    "get_employee": "Zoho answers GET /employees/{employee_id} with HTTP 405; list_employees covers it",
}

# Parameters the live API requires that the specs omit.
MISSING_PARAMS = {
    "list_bank_account_match_filters": [
        {
            "name": "account_id",
            "in": "query",
            "required": True,
            "description": "ID of the bank account whose match filters to list.",
            "schema": {"type": "string"},
        }
    ],
}

DROPPED_PARAMS = {"organization_id"}
STRIPPED_KEYS = {"example", "examples", "x-node_available_in", "x-node_unavailable_in"}
HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def clean_text(text: str | None) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return re.sub(r"\s+", " ", text).strip()


class Spec:
    def __init__(self, path: Path):
        self.name = path.name
        self.doc = yaml.safe_load(path.read_text())

    def resolve(self, node, seen: tuple[str, ...] = ()):
        if isinstance(node, dict):
            ref = node.get("$ref")
            if ref is not None:
                if ref in seen:
                    return {"type": "object"}
                target = self.doc
                for part in ref.removeprefix("#/").split("/"):
                    target = target[part]
                return self.resolve(target, seen + (ref,))
            return {
                k: self.resolve(v, seen)
                for k, v in node.items()
                if k not in STRIPPED_KEYS
            }
        if isinstance(node, list):
            return [self.resolve(v, seen) for v in node]
        if isinstance(node, str):
            return clean_text(node) if "<" in node else node
        return node


def index_operations() -> dict[str, tuple[Spec, str, str, dict, list]]:
    index: dict[str, tuple[Spec, str, str, dict, list]] = {}
    for path in sorted(SPEC_DIR.glob("*.yml")):
        spec = Spec(path)
        for route, item in spec.doc["paths"].items():
            shared = item.get("parameters", [])
            for method, op in item.items():
                if method not in HTTP_METHODS:
                    continue
                op_id = op["operationId"]
                if op_id in index:
                    sys.exit(f"duplicate operationId {op_id} in {spec.name}")
                index[op_id] = (spec, method.upper(), route, op, shared)
    return index


def is_binary(schema: dict) -> bool:
    return schema.get("format") == "binary"


def build_tool(spec: Spec, method: str, route: str, op: dict, shared: list, row: dict) -> dict:
    params: dict[tuple[str, str], dict] = {}
    for raw in shared + op.get("parameters", []) + MISSING_PARAMS.get(op["operationId"], []):
        p = spec.resolve(raw)
        params[(p["name"], p["in"])] = p

    properties: dict[str, dict] = {}
    required: list[str] = []
    arguments: list[dict] = []

    def add(wire: str, location: str, schema: dict, description: str, is_required: bool):
        name = wire if wire not in properties else f"{location}_{wire}"
        if name in properties:
            sys.exit(f"{op['operationId']}: argument name clash on {wire}")
        if location == "file":
            schema = {"type": "string"}
            description = f"Local path of the file to upload. {description}".strip()
        prop = dict(schema)
        if description:
            prop["description"] = description
        properties[name] = prop
        arguments.append({"name": name, "in": location, "wire": wire})
        if is_required:
            required.append(name)

    for (name, location), p in params.items():
        if name in DROPPED_PARAMS:
            continue
        schema = p.get("schema", {"type": "string"})
        if location == "header":
            continue
        kind = "file" if is_binary(schema) else location
        add(name, kind, schema, clean_text(p.get("description")), location == "path" or p.get("required", False))

    body = op.get("requestBody")
    if body:
        content = spec.resolve(body)["content"]
        if "application/json" in content:
            schema = content["application/json"].get("schema", {"type": "object"})
            add("body", "body", schema, "JSON request body.", body.get("required", True))
        elif "multipart/form-data" in content:
            schema = content["multipart/form-data"].get("schema", {})
            needed = set(schema.get("required", []))
            for name, prop in schema.get("properties", {}).items():
                add(name, "file" if is_binary(prop) else "form", prop, clean_text(prop.get("description")), name in needed)
        else:
            sys.exit(f"{op['operationId']}: unsupported request content {list(content)}")

    op_type = op.get("x-mcp-operation-type") or UNTAGGED_OPERATION_TYPES.get(op["operationId"])
    if op_type is None:
        sys.exit(f"{op['operationId']}: no operation type")

    summary = clean_text(op.get("summary")).rstrip(".")
    detail = clean_text(op.get("description"))
    description = summary if not detail or detail.rstrip(".") == summary else f"{summary}. {detail}"
    description = f"{description} [{method} {route}]"

    input_schema: dict = {"type": "object", "properties": properties}
    if required:
        input_schema["required"] = required

    return {
        "name": op["operationId"],
        "title": summary,
        "description": description,
        "method": method,
        "path": route,
        "operation_type": op_type,
        "scope": row["scope"],
        "arguments": arguments,
        "input_schema": input_schema,
    }


def build_manifests() -> dict[str, dict]:
    index = index_operations()
    module_to_server = {m: s for s, cfg in SERVERS.items() for m in cfg["modules"]}
    tools: dict[str, list[dict]] = {s: [] for s in SERVERS}

    with CHECKLIST.open() as f:
        rows = [r for r in csv.DictReader(f) if r["need"] == "Yes" and r["operationId"] not in UNSUPPORTED_OPERATIONS]

    for row in rows:
        server = module_to_server.get(row["module"])
        if server is None:
            sys.exit(f"module {row['module']!r} is selected on the checklist but assigned to no server")
        op_id = row["operationId"]
        if op_id not in index:
            sys.exit(f"{op_id} is on the checklist but not in the specs")
        spec, method, route, op, shared = index[op_id]
        if (method, route) != (row["method"], row["endpoint"]):
            sys.exit(f"{op_id}: checklist says {row['method']} {row['endpoint']}, spec says {method} {route}")
        tools[server].append(build_tool(spec, method, route, op, shared, row))

    manifests = {}
    for server, cfg in SERVERS.items():
        found = len(tools[server])
        if found != cfg["expected"]:
            sys.exit(f"{server}: {found} tools selected, design says {cfg['expected']}")
        manifests[server] = {
            "server": server,
            "title": cfg["title"],
            "instructions": cfg["instructions"],
            "scopes": sorted({t["scope"] for t in tools[server]}),
            "tools": sorted(tools[server], key=lambda t: t["name"]),
        }
    return manifests


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for server, manifest in build_manifests().items():
        (OUT_DIR / f"{server}.json").write_text(json.dumps(manifest, indent=1) + "\n")
        print(f"{server}: {len(manifest['tools'])} tools, {len(manifest['scopes'])} scopes")


if __name__ == "__main__":
    main()
