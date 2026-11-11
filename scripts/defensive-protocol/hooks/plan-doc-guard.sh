#!/usr/bin/env bash
# plan-doc-guard.sh — optional PreToolUse hook (matcher "Write"): deny a full-file Write to an
# EXISTING plan document, steering to a targeted Edit (rules/plan-document-writes.md).
# Creating a new plan document with Write stays allowed.
#
# Plan documents are matched by basename: .claude/toolkit.config.json -> planDocGuard.basenames,
# default ["progress.txt", "prd.md", "ARCHITECTURE_AND_DESIGN.md"].
# Installed only with: bash scripts/defensive-protocol/install.sh --with plan-doc-guard <target>
# Fails open (exit 0) on unreadable input or config: it is a discipline aid, not a security control.
set -uo pipefail

command -v jq >/dev/null 2>&1 || exit 0
INPUT="$(cat)"
TOOL="$(printf '%s' "$INPUT" | jq -r '.tool_name // empty' 2>/dev/null)" || exit 0
[[ "$TOOL" == "Write" ]] || exit 0
FP="$(printf '%s' "$INPUT" | jq -r '.tool_input.file_path // empty' 2>/dev/null)"
[[ -n "$FP" ]] || exit 0
CWD="$(printf '%s' "$INPUT" | jq -r '.cwd // empty' 2>/dev/null)"
[[ "$FP" == /* ]] || FP="${CWD:-$PWD}/$FP"
[[ -e "$FP" ]] || exit 0

ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}"
CFG="$ROOT/.claude/toolkit.config.json"
NAMES='["progress.txt","prd.md","ARCHITECTURE_AND_DESIGN.md"]'
if [[ -f "$CFG" ]]; then
  CUSTOM="$(jq -c '.planDocGuard.basenames // empty | select(type == "array")' "$CFG" 2>/dev/null)"
  [[ -n "$CUSTOM" ]] && NAMES="$CUSTOM"
fi

BASE="$(basename "$FP")"
if jq -e --arg b "$BASE" 'index($b) != null' <<< "$NAMES" >/dev/null 2>&1; then
  jq -nc --arg f "$BASE" '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny",
    permissionDecisionReason: ("PLAN-DOC: \($f) exists. A full-file Write can drop sections outside the part being changed. Read it, then use a targeted Edit, then re-read (rules/plan-document-writes.md).")}}'
fi
exit 0
