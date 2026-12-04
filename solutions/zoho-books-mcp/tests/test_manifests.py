import csv
import importlib.util
from pathlib import Path

from zoho_books_mcp.server import load_manifest, server_names

ROOT = Path(__file__).resolve().parent.parent


def load_generator():
    spec = importlib.util.spec_from_file_location("gen", ROOT / "scripts/generate_manifests.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    return gen


DESIGN_COUNTS = {
    "bank-reconciliation": 56,
    "purchase-ledger": 22,
    "sales-ledger": 82,
    "projects-and-time": 46,
    "controller": 33,
    "shared-reference": 13,
}


def checklist(need: str) -> set[str]:
    with (ROOT / "docs/source/api-capabilities-checklist.csv").open() as f:
        return {r["operationId"] for r in csv.DictReader(f) if r["need"] == need}


def test_each_server_has_the_design_tool_count():
    assert {s: len(load_manifest(s)["tools"]) for s in server_names()} == DESIGN_COUNTS


def test_servers_together_expose_exactly_the_supported_checklist_yes_operations():
    names = [t["name"] for s in server_names() for t in load_manifest(s)["tools"]]
    assert len(names) == len(set(names))
    unsupported = set(load_generator().UNSUPPORTED_OPERATIONS)
    assert unsupported <= checklist("Yes")
    assert set(names) == checklist("Yes") - unsupported


def test_committed_manifests_match_a_fresh_generation():
    assert load_generator().build_manifests() == {s: load_manifest(s) for s in server_names()}


def test_controller_cannot_change_transaction_locks():
    tools = load_manifest("controller")["tools"]
    locks = [t for t in tools if "lock" in t["name"]]
    assert locks and all(t["method"] == "GET" for t in locks)


def test_tools_marked_read_only_are_all_get_requests():
    for s in server_names():
        for t in load_manifest(s)["tools"]:
            if t["operation_type"] == "read":
                assert t["method"] == "GET", t["name"]


def test_organization_id_is_never_a_tool_argument():
    for s in server_names():
        for t in load_manifest(s)["tools"]:
            assert "organization_id" not in t["input_schema"]["properties"], t["name"]
