#!/usr/bin/env bash
set -euo pipefail

# Install the agent-delegation rule and its UserPromptSubmit hook
# into a target Claude Code project.
#
# The hook injects a one-line reminder when the user's prompt matches
# bulk-work keywords, forcing the agent to consult the delegation matrix
# before its first tool call.
#
# Usage:
#   bash scripts/agent-delegation/install.sh [--accept-local|--force] <target-repo-path>
#
# Effects on the target:
#   - <target>/.claude/rules/agent-delegation.md      copied (added | updated | unchanged |
#                                                     modified: kept, .upstream written, exit 3)
#   - <target>/.claude/settings.json                  hook merged (added | already installed)
#   - <target>/.claude/.toolkit-manifest.json         install manifest
#   - <target>/.claude/toolkit.config.json            created once from the template
#
# Idempotent: re-running does not duplicate the hook entry (settings.json and
# settings.local.json are both checked).
# Dependencies: jq

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
COMMON="$REPO_ROOT/scripts/lib/install-common.sh"
if [[ ! -f "$COMMON" ]]; then
  echo "ERROR: $COMMON not found. Run this installer from a full checkout of the library." >&2
  exit 1
fi
# shellcheck source-path=SCRIPTDIR source=../lib/install-common.sh
source "$COMMON"

USAGE="Usage: bash scripts/agent-delegation/install.sh [--accept-local|--force] <target-repo-path>"
TARGET_INPUT=""
while [[ $# -gt 0 ]]; do
  if ic_parse_mode_flag "$1"; then shift; continue; fi
  case "$1" in
    -*) echo "ERROR: Unknown option: $1" >&2; echo "$USAGE" >&2; exit 1 ;;
    *)
      [[ -z "$TARGET_INPUT" ]] || { echo "$USAGE" >&2; exit 1; }
      TARGET_INPUT="$1"; shift ;;
  esac
done
if [[ -z "$TARGET_INPUT" ]]; then
  echo "$USAGE" >&2
  exit 1
fi

if ! command -v jq >/dev/null 2>&1; then
  echo "ERROR: jq is required but not installed." >&2
  echo "       macOS:  brew install jq" >&2
  echo "       Debian: sudo apt install jq" >&2
  exit 1
fi

if [[ ! -d "$TARGET_INPUT" ]]; then
  echo "ERROR: Target is not a directory: $TARGET_INPUT" >&2
  exit 1
fi

TARGET="$(cd "$TARGET_INPUT" && pwd)"
SETTINGS="$TARGET/.claude/settings.json"

echo "==> Installing agent-delegation rule into $TARGET"
ic_init "$TARGET" "agent-delegation" "$REPO_ROOT"
ic_ensure_config

# 1. Copy the rule file (a locally edited copy is kept; see install-common.sh)
mkdir -p "$TARGET/.claude/rules"
ic_install_file "rules/agent-delegation.md" "$TARGET/.claude/rules/agent-delegation.md" "Rule"

# 2. Ensure the settings files are valid JSON before any merge attempt.
ic_settings_ensure "$SETTINGS"
if [[ -f "$TARGET/.claude/settings.local.json" ]]; then
  ic_settings_ensure "$TARGET/.claude/settings.local.json"
fi

# 3. Hook command (literal — heredoc is single-quoted, no expansion).
#    First line must contain the marker used for idempotency. Bumping the
#    marker (v1 → v2) replaces the v1 entry, which the unversioned marker
#    prefix identifies (the hook is inline, so there is no script name).
#    To change the keyword set, edit the heredoc below and bump the marker.
HOOK_MARKER="agent-delegation-hook v1"
HOOK_COMMAND=$(cat <<'EOF'
# agent-delegation-hook v1
prompt=$(jq -r '.prompt' < /dev/stdin)
if printf '%s' "$prompt" | grep -Eqi 'audit|categorize|review all|find every|across the docs|enumerate|inventory|sweep'; then
  printf 'Reminder (agent-delegation rule): if this task involves bulk discovery (>5 reads, repo-wide grep, multi-file audit), state your delegation decision before the first tool call.\n'
fi
exit 0
EOF
)

# 4. Merge (idempotent across settings.json and settings.local.json).
ic_merge_hook "$HOOK_MARKER" "UserPromptSubmit" "*" "$HOOK_COMMAND" 5 "" \
  "# agent-delegation-hook " "agent-delegation (UserPromptSubmit/*)"

echo "==> Done. Restart Claude Code in $TARGET to pick up changes."
ic_finish
