#!/usr/bin/env bash
# F6.1 — Mechanical test entry point (Tier 1).
# Runs bats hook tests (incl. the hard-block case table), installer tests, and a
# rule-sync check against a temporary install.
# Usage: bash scripts/defensive-protocol/test.sh
# Behavioral eval (Tier 2): bash scripts/defensive-protocol/eval/run-trials.sh

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

PASS=0
FAIL=0

_header() { printf '\n=== %s ===\n' "$1"; }
_ok()     { printf 'PASS: %s\n' "$1"; PASS=$((PASS + 1)); }
_fail()   { printf 'FAIL: %s\n' "$1"; FAIL=$((FAIL + 1)); }

# ── Prereqs ───────────────────────────────────────────────────────────────────

_header "Prerequisite check"

if ! command -v bats >/dev/null 2>&1; then
  printf 'ERROR: bats not found. Install bats-core: https://github.com/bats-core/bats-core\n' >&2
  exit 1
fi
_ok "bats: $(bats --version)"

if ! command -v jq >/dev/null 2>&1; then
  printf 'ERROR: jq not found. Install jq first.\n' >&2
  exit 1
fi
_ok "jq: $(jq --version)"

# ── Tier 1a: Hook tests ───────────────────────────────────────────────────────

_run_bats() {  # _run_bats LABEL FILE
  _header "$1 ($2)"
  if bats "$PROJECT_ROOT/$2"; then _ok "$(basename "$2")"; else _fail "$(basename "$2")"; fi
}

if ! command -v python3 >/dev/null 2>&1; then
  printf 'ERROR: python3 not found. The hard-block and high-risk hooks need it.\n' >&2
  exit 1
fi

_run_bats "Tier 1a: Hook tests" tests/hooks.bats
_run_bats "Tier 1a2: Hard-block case table" tests/hard-block.bats

# ── Tier 1b: Installer tests ──────────────────────────────────────────────────

_run_bats "Tier 1b: Installer tests" tests/installer.bats
_run_bats "Tier 1b2: Over-engineering installer tests" tests/installer-over-engineering.bats
_run_bats "Tier 1b3: Install manifest and local-edit protection" tests/installer-common.bats
_run_bats "Tier 1b4: Deny baseline and optional hooks" tests/installer-deny.bats

# ── Tier 1c: Rule-sync check ──────────────────────────────────────────────────
# Install into a temporary target and compare the dp2 rules the installer
# installs (only defensive-protocol-v2-*.md) with their rules/ sources.

_header "Tier 1c: Rule-sync (installed dp2 rules == rules/ sources)"
RULES_SRC="$PROJECT_ROOT/rules"
SYNC_TMP="$(mktemp -d "${TMPDIR:-/tmp}/dp2-rulesync.XXXXXX")"
SYNC_FAIL=0
if ! bash "$SCRIPT_DIR/install.sh" "$SYNC_TMP" >/dev/null 2>&1; then
  _fail "rule-sync: install into a temporary target failed"
else
  n=0
  while IFS= read -r fname; do
    n=$((n + 1))
    dst="$SYNC_TMP/.claude/rules/$fname"
    if [ ! -f "$dst" ]; then
      printf 'NOT INSTALLED: %s\n' "$fname"
      SYNC_FAIL=1
    elif ! cmp -s "$RULES_SRC/$fname" "$dst"; then
      printf 'DIFFERS: %s\n' "$fname"
      SYNC_FAIL=1
    fi
  done < <(find "$RULES_SRC" -maxdepth 1 -name 'defensive-protocol-v2-*.md' -exec basename {} \; | sort)
  if [ "$SYNC_FAIL" -eq 0 ] && [ "$n" -eq 4 ]; then
    _ok "the 4 installed dp2 rules are byte-identical to rules/"
  else
    _fail "rule-sync: $n dp2 rules found; installed copies missing or different"
  fi
fi
rm -rf "$SYNC_TMP"

# ── Summary ───────────────────────────────────────────────────────────────────

_header "Summary"
printf 'PASS: %d  FAIL: %d\n' "$PASS" "$FAIL"
printf '\nBehavioral eval (Tier 2, run on demand):\n'
printf '  bash scripts/defensive-protocol/eval/run-trials.sh [--trials N]\n'

if [ "$FAIL" -gt 0 ]; then
  printf '\nResult: FAIL\n'
  exit 1
fi
printf '\nResult: PASS\n'
exit 0
