#!/usr/bin/env bash
# shellcheck disable=SC2016  # jq programs and hook commands are deliberately single-quoted
set -euo pipefail

# scripts/defensive-protocol/install.sh
# Idempotent installer for Defensive Protocol v2 enforcement layer.
#
# Installs into a target Claude Code project:
#   - Rule trio            -> <target>/.claude/rules/
#   - Hook scripts         -> <target>/scripts/defensive-protocol/hooks/
#   - Hook entries         -> <target>/.claude/settings.json  (jq-merged, versioned markers)
#   - Active-Rules block   -> <target>/CLAUDE.md              (sentinel-guarded)
#   - State dirs           -> <target>/agents/{investigations,memory}/
#
#   - Install manifest     -> <target>/.claude/.toolkit-manifest.json
#   - Project config       -> <target>/.claude/toolkit.config.json (created once, never overwritten)
#
# Usage:
#   bash scripts/defensive-protocol/install.sh [--accept-local|--force]
#        [--deny core,iac|none] [--deny-target local|shared]
#        [--with plan-doc-guard] [--with aws-session-check] <target-repo-path>
#
# Deny baseline: --deny defaults to "core" (force-push, codex review --uncommitted,
# executable-bit chmod, bulk staging, git commit -a); add "iac" for local IaC mutation.
# Rules go to .claude/settings.local.json unless --deny-target shared.
#
# Local edits are never overwritten: see scripts/lib/install-common.sh (exit 3,
# <file>.upstream, --accept-local / --force).
#
# Prerequisites: jq  (hard-fails loudly if absent — Design Decision #15)
# Design Decisions: #14 (versioned markers + sentinel), #15 (fail-loud), #19 (no chmod +x)
# Idempotent: re-running produces no changes (verified by tests/installer-*.bats)

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

COMMON="$REPO_ROOT/scripts/lib/install-common.sh"
if [[ ! -f "$COMMON" ]]; then
  printf 'ERROR: %s not found.\n' "$COMMON" >&2
  printf '       Run this installer from a full checkout of the library.\n' >&2
  exit 1
fi
# shellcheck source-path=SCRIPTDIR source=../lib/install-common.sh
source "$COMMON"

# ── Prerequisites ─────────────────────────────────────────────────────────────

if ! command -v python3 >/dev/null 2>&1; then
  printf 'ERROR: python3 is required but not found in PATH.\n' >&2
  printf '       The hard-block and high-risk hooks parse commands with hooks/lib/cmdparse.py.\n' >&2
  exit 1
fi

if ! command -v jq >/dev/null 2>&1; then
  printf 'ERROR: jq is required but not found in PATH.\n' >&2
  printf '       Hooks and installer both require jq (Design Decision #5, #15).\n' >&2
  printf '       macOS:  brew install jq\n' >&2
  printf '       Debian: sudo apt-get install jq\n' >&2
  printf '       Other:  https://stedolan.github.io/jq/download/\n' >&2
  exit 1
fi

# ── Arguments ─────────────────────────────────────────────────────────────────

USAGE='Usage: bash scripts/defensive-protocol/install.sh [--accept-local|--force]
         [--deny core,iac|none] [--deny-target local|shared] [--with plan-doc-guard|aws-session-check]...
         <target-repo-path>'
TARGET_INPUT=""
DENY_SETS="core"
DENY_TARGET="local"
WITH=" "
while [[ $# -gt 0 ]]; do
  if ic_parse_mode_flag "$1"; then shift; continue; fi
  case "$1" in
    --deny|--deny-target|--with)
      [[ $# -ge 2 ]] || { printf 'ERROR: %s requires a value.\n%s\n' "$1" "$USAGE" >&2; exit 1; }
      case "$1" in
        --deny) DENY_SETS="$2" ;;
        --deny-target)
          [[ "$2" == "local" || "$2" == "shared" ]] || { printf 'ERROR: --deny-target is local or shared.\n' >&2; exit 1; }
          DENY_TARGET="$2" ;;
        --with)
          [[ "$2" == "plan-doc-guard" || "$2" == "aws-session-check" ]] \
            || { printf 'ERROR: --with takes plan-doc-guard or aws-session-check.\n' >&2; exit 1; }
          WITH="$WITH$2 " ;;
      esac
      shift 2 ;;
    -*) printf 'ERROR: Unknown option: %s\n%s\n' "$1" "$USAGE" >&2; exit 1 ;;
    *)
      [[ -z "$TARGET_INPUT" ]] || { printf '%s\n' "$USAGE" >&2; exit 1; }
      TARGET_INPUT="$1"; shift ;;
  esac
done
if [[ -z "$TARGET_INPUT" ]]; then
  printf '%s\n' "$USAGE" >&2
  exit 1
fi
if [[ ! -d "$TARGET_INPUT" ]]; then
  printf 'ERROR: Target is not a directory: %s\n' "$TARGET_INPUT" >&2
  exit 1
fi

TARGET="$(cd "$TARGET_INPUT" && pwd)"
CLAUDE_RULES_DST="$TARGET/.claude/rules"
HOOKS_DST="$TARGET/scripts/defensive-protocol/hooks"
SETTINGS="$TARGET/.claude/settings.json"
CLAUDE_MD="$TARGET/CLAUDE.md"

printf '==> Installing Defensive Protocol v2 into %s\n' "$TARGET"

ic_init "$TARGET" "defensive-protocol" "$REPO_ROOT"
ic_ensure_config

# ── 1. Directories ────────────────────────────────────────────────────────────

mkdir -p "$CLAUDE_RULES_DST"
mkdir -p "$HOOKS_DST"
mkdir -p "$TARGET/agents/investigations"
mkdir -p "$TARGET/agents/memory"
printf '==> Dirs:  .claude/rules/  scripts/defensive-protocol/hooks/  agents/{investigations,memory}/\n'

# ── 2. File copy (rules + hook scripts) ──────────────────────────────────────
# Locally edited files are kept (with <file>.upstream beside them; exit 3 at the end).

DP2_RULES=(
  defensive-protocol-v2-anti-slop.md
  defensive-protocol-v2-epistemology.md
  defensive-protocol-v2-session-management.md
  defensive-protocol-v2-over-engineering.md
)
DP2_HOOKS=(
  chmod-block.sh
  hard-block.sh
  high-risk-gate.sh
  failure-reminder.sh
  pre-write.sh
  over-engineering-reminder.sh
)
[[ "$WITH" == *" plan-doc-guard "* ]] && DP2_HOOKS+=(plan-doc-guard.sh)
[[ "$WITH" == *" aws-session-check "* ]] && DP2_HOOKS+=(aws-session-check.sh)
for f in "${DP2_RULES[@]}"; do
  ic_install_file "rules/$f" "$CLAUDE_RULES_DST/$f" "Rule"
done
for f in "${DP2_HOOKS[@]}"; do
  ic_install_file "scripts/defensive-protocol/hooks/$f" "$HOOKS_DST/$f" "Hook script"
done
# Shared command parser used by hard-block.sh and high-risk-gate.sh (found relative to them).
mkdir -p "$HOOKS_DST/lib"
ic_install_file "scripts/defensive-protocol/hooks/lib/cmdparse.py" "$HOOKS_DST/lib/cmdparse.py" "Hook library"

# ── 3. settings.json — validate / create ─────────────────────────────────────

ic_settings_ensure "$SETTINGS"
[[ -f "$TARGET/.claude/settings.local.json" ]] && ic_settings_ensure "$TARGET/.claude/settings.local.json"

# ── 4. Merge hook entries (idempotent, versioned markers) ─────────────────────
# Each hook embeds a marker as its first line; the idempotency check scans
# settings.json and settings.local.json. Commands are anchored at
# $CLAUDE_PROJECT_DIR (left unexpanded for Claude Code to resolve at runtime),
# so they survive a changed Bash cwd. Any older entry for the same hook script
# (v1 relative path, hand-wired absolute path) is replaced in place by the v2
# entry. Bump the version suffix to force re-installation.

_dp2_hook() {  # NAME EVENT MATCHER SCRIPT LABEL [KEEP] [EXTRA_JSON]
  local name="$1" event="$2" matcher="$3" script="$4" label="$5" keep="${6:-}" extra="${7:-}"
  # shellcheck disable=SC2016  # $CLAUDE_PROJECT_DIR must reach settings.json unexpanded
  ic_merge_hook \
    "# dp2-$name v2" \
    "$event" "$matcher" \
    "# dp2-$name v2
bash \"\$CLAUDE_PROJECT_DIR/scripts/defensive-protocol/hooks/$script\"" \
    5 "" \
    "defensive-protocol/hooks/$script" \
    "$label" "$keep" "$extra"
}

# PreToolUse / Bash: chmod hard-block
_dp2_hook chmod-block PreToolUse "Bash" chmod-block.sh "chmod-block (PreToolUse/Bash)"
# PreToolUse / Bash and Edit|Write|NotebookEdit: hard block (exit 2) — IaC mutation,
# force-push, codex review --uncommitted, and hardBlock config (protected paths, wrappers)
# onFailure "block": a timed-out or crashed hook blocks instead of letting the call through.
_dp2_hook hard-block PreToolUse "Bash" hard-block.sh "hard-block (PreToolUse/Bash)" "# dp2-hard-block-edit " \
  '{"onFailure":"block"}'
ic_merge_hook \
  "# dp2-hard-block-edit v2" \
  "PreToolUse" "Edit|Write|NotebookEdit" \
  "# dp2-hard-block-edit v2
bash \"\$CLAUDE_PROJECT_DIR/scripts/defensive-protocol/hooks/hard-block.sh\"" \
  5 "" \
  "# dp2-hard-block-edit " \
  "hard-block (PreToolUse/Edit|Write|NotebookEdit)" "" '{"onFailure":"block"}'
# PreToolUse / Bash: high-risk gate (ask)
_dp2_hook high-risk PreToolUse "Bash" high-risk-gate.sh "high-risk-gate (PreToolUse/Bash)"
# PreToolUse / Edit|Write|mcp__.*: overwrite reminder
_dp2_hook pre-write PreToolUse "Edit|Write|mcp__.*" pre-write.sh "pre-write (PreToolUse/Edit|Write|mcp__.*)"
# PostToolUseFailure: FAILED/THEORY/PROPOSE reminder
_dp2_hook failure PostToolUseFailure "" failure-reminder.sh "failure-reminder (PostToolUseFailure)"
# UserPromptSubmit: over-engineering pre-build reminder
_dp2_hook oe-reminder UserPromptSubmit "*" over-engineering-reminder.sh "over-engineering-reminder (UserPromptSubmit/*)"
# Optional (--with): Write to an existing plan document denied; SSO token expiry at session start
if [[ "$WITH" == *" plan-doc-guard "* ]]; then
  _dp2_hook plan-doc-guard PreToolUse "Write" plan-doc-guard.sh "plan-doc-guard (PreToolUse/Write)"
fi
if [[ "$WITH" == *" aws-session-check "* ]]; then
  _dp2_hook aws-session SessionStart "*" aws-session-check.sh "aws-session-check (SessionStart)"
fi

# ── 4b. Deny baseline (permissions.deny) ──────────────────────────────────────
# Sets from scripts/defensive-protocol/settings/deny-baseline.json (default: core) go to
# settings.local.json, or settings.json with --deny-target shared. Path denies generated
# from hardBlock.protectedPaths always go to settings.local.json, as Edit(/<glob>/**) only:
# Claude Code enforces path rules through Edit (covering every file-editing tool) and Read,
# and accepts but never matches Write(...) or NotebookEdit(...) path rules. Every rule written is
# recorded in the manifest (.denies); a recorded rule the user has since removed is
# reported and NOT re-added unless --force. Allow entries a deny shadows are reported.

DENY_SRC="$REPO_ROOT/scripts/defensive-protocol/settings/deny-baseline.json"
_deny_rules_for() {  # FILE-ROLE -> JSON array of rules to merge there
  local sets_json
  sets_json="$(jq -nc --arg s "$DENY_SETS" '$s | split(",") | map(select(length > 0))')"
  jq -c --argjson want "$sets_json" '
    [ $want[] as $w | if $w == "none" then empty
      elif (.sets[$w] // null) == null then error("unknown deny set: \($w)")
      else .sets[$w][] end ] | unique' "$DENY_SRC"
}
_path_denies() {
  # protectedPaths use permission-rule anchoring: "x" and "/x" are project-rooted, "//x" is
  # absolute. Each glob yields Edit(<g>) for a file and Edit(<g>/**) for a directory tree.
  [[ -f "$IC_CONFIG" ]] || { echo '[]'; return; }
  jq -c '
    (.hardBlock.protectedPaths // []) as $p | (.hardBlock.protectedPathExemptions // []) as $e
    | def lit: split("*")[0] | split("?")[0] | split("[")[0];
      def norm: if startswith("//") then . elif startswith("/") then . else "/" + . end | rtrimstr("/");
    [ $p[] | select(type == "string") | norm as $g
        | ($g | lit) as $lit
        | select(([$e[] | select(type == "string") | norm | select(startswith($lit))] | length) == 0)
        | "Edit(\($g))", "Edit(\($g)/**)" ]' "$IC_CONFIG"
}
_merge_denies() {  # FILE RULES_JSON KIND(set|path)
  local f="$1" rules="$2" kind="${3:-set}" rel added kept
  rel="${f#"$TARGET"/}"
  [[ "$rules" == "[]" ]] && return
  ic_settings_ensure "$f"
  local recorded='[]'
  [[ -f "$IC_MANIFEST" ]] && recorded="$(jq -c --arg f "$rel" '[.denies // [] | .[] | select(.file == $f) | .rule]' "$IC_MANIFEST")"
  # rules to add: missing from the file, and (unless --force) never recorded as installed
  local plan
  plan="$(jq -c --argjson r "$rules" --argjson rec "$recorded" --arg force "$([[ "$IC_MODE" == force ]] && echo 1)" '
    (.permissions.deny // []) as $have
    | { add:  [ $r[] | select(. as $x | ($have | index($x)) == null)
                     | select(. as $x | $force == "1" or (($rec | index($x)) == null)) ],
        kept_removed: [ $r[] | select(. as $x | ($have | index($x)) == null and ($rec | index($x)) != null and $force != "1") ] }' "$f")"
  added="$(jq -c '.add' <<< "$plan")"
  kept="$(jq -r '.kept_removed[]' <<< "$plan")"
  if [[ "$added" != "[]" ]]; then
    _ic_jq_inplace "$f" --argjson a "$added" '.permissions = (.permissions // {}) | .permissions.deny = ((.permissions.deny // []) + $a)'
  fi
  printf '==> Deny  %s: %s added, %s already present\n' "$rel" "$(jq 'length' <<< "$added")" \
    "$(jq --argjson r "$rules" '(.permissions.deny // []) as $h | [ $r[] | select(. as $x | ($h | index($x)) != null) ] | length' "$f")"
  if [[ -n "$kept" ]]; then
    printf '==> Deny  not re-added (removed by you since a previous install; --force restores):\n'
    while IFS= read -r k; do printf '      %s\n' "$k"; done <<< "$kept"
  fi
  # record every rule this installer manages in this file
  if [[ ! -f "$IC_MANIFEST" ]]; then printf '{"version":1,"files":{}}' > "$IC_MANIFEST"; fi
  _ic_jq_inplace "$IC_MANIFEST" --arg f "$rel" --argjson r "$rules" --arg k "$kind" \
    '.denies = (((.denies // []) + [ $r[] | {file: $f, rule: ., kind: $k} ]) | unique_by([.file, .rule]))'
}

# Generated path denies that the current config no longer produces: warn while they are
# still in the settings file (an installer should not silently delete a deny), and drop the
# manifest record once the user has removed them.
_stale_path_denies() {  # FILE CURRENT_PATH_RULES_JSON
  local f="$1" current="$2" rel stale
  rel="${f#"$TARGET"/}"
  [[ -f "$IC_MANIFEST" ]] || return 0
  stale="$(jq -c --arg f "$rel" --argjson cur "$current" \
    '[.denies // [] | .[] | select(.file == $f and .kind == "path") | .rule | select(. as $x | ($cur | index($x)) == null)]' \
    "$IC_MANIFEST")"
  [[ "$stale" == "[]" ]] && return 0
  local present='[]'
  [[ -f "$f" ]] && present="$(jq -c --argjson s "$stale" '[(.permissions.deny // [])[] | select(. as $x | ($s | index($x)) != null)]' "$f")"
  jq -r '.[]' <<< "$present" | while IFS= read -r r; do
    printf 'WARN: %s: %s is no longer generated from hardBlock.protectedPaths; remove it by hand if that is intended\n' "$rel" "$r" >&2
  done
  _ic_jq_inplace "$IC_MANIFEST" --arg f "$rel" --argjson s "$stale" --argjson p "$present" \
    '.denies = [ .denies[] | select((.file == $f and (.rule as $x | ($s | index($x)) != null) and (.rule as $x | ($p | index($x)) == null)) | not) ]'
}

if [[ "$DENY_SETS" != "none" ]]; then
  RULES="$(_deny_rules_for)" || { printf 'ERROR: --deny %s: unknown set (sets: core, iac, none).\n' "$DENY_SETS" >&2; exit 1; }
else
  RULES='[]'
fi
if [[ "$DENY_TARGET" == "shared" ]]; then DENY_FILE="$TARGET/.claude/settings.json"; else DENY_FILE="$TARGET/.claude/settings.local.json"; fi
_merge_denies "$DENY_FILE" "$RULES" set
PATH_RULES="$(_path_denies)"
_merge_denies "$TARGET/.claude/settings.local.json" "$PATH_RULES" path
_stale_path_denies "$TARGET/.claude/settings.local.json" "$PATH_RULES"

# Shadowed allows: deny always wins, so an allow covered by a deny is dead (or partly so).
ALL_DENY="$(jq -nc --argjson a "$RULES" --argjson b "$PATH_RULES" '$a + $b')"
while IFS= read -r f; do
  # one line per allow entry: dead (a deny covers all of it) or partly shadowed
  jq -r --argjson d "$ALL_DENY" '
    def pre: sub("(:\\*|\\*)\\)$"; ")") | sub("\\)$"; "");
    (.permissions.allow // [])[] as $a
    | ($a | pre) as $ap
    | [ $d[] | select(. as $x | $ap | startswith($x | pre)) ] as $dead
    | [ $d[] | select(. as $x | ($x | pre | startswith($ap)) and (($ap | startswith($x | pre)) | not)) ] as $part
    | if ($dead | length) > 0 then "\($a) is dead: denied by \($dead[0])"
      elif ($part | length) > 0 then
        "\($a) is partly shadowed by \($part | length) deny rule(s), e.g. \($part[0])"
      else empty end' "$f" 2>/dev/null | sed "s|^|WARN: $(basename "$f"): |" >&2
done < <(ic_settings_files)

# ── 5. CLAUDE.md — Active-Rules sentinel block ────────────────────────────────
# Idempotent: checks for BEGIN sentinel before writing.
# Block content matches this project's canonical CLAUDE.md block (Feature 3.3).

SENTINEL_BEGIN='<!-- BEGIN DEFENSIVE-PROTOCOL-V2 -->'

_claude_md_block() {
  cat << 'BLOCK_EOF'
<!-- BEGIN DEFENSIVE-PROTOCOL-V2 -->
## Active Rules — Defensive Protocol v2

Loaded rules: `.claude/rules/defensive-protocol-v2-anti-slop.md`, `.claude/rules/defensive-protocol-v2-epistemology.md`, `.claude/rules/defensive-protocol-v2-session-management.md`

### Hard Behaviors (enforced by hooks)

- **Destructive Bash commands** (`rm -rf`, `git push --force`, `git reset --hard`, `git rebase`, `git branch -D`, `git commit --amend`, `DROP`, `migrate`) — paused for user confirmation before execution.
- **`chmod +x` / executable-bit modes** — hard-blocked (`exit 2`). Always invoke scripts with `bash script.sh`, never `./script.sh`.
- **Local IaC mutation, force-push, `codex review --uncommitted`** — hard-blocked (`exit 2`) by `hard-block.sh` in any argument order; `.claude/toolkit.config.json` → `hardBlock` adds protected paths and deploy wrappers.
- **Write / Edit / MCP tool calls** — advisory reminder fires before any overwrite or delete.
- **Tool failures** — FAILED/THEORY/PROPOSE reminder injected after the failure.

### Soft Behaviors (rule text — self-applied)

- **Autonomy check** — before significant decisions, evaluate blast radius and reversibility; ask when wrong costs more than waiting.
- **Contradiction handling** — when instructions conflict, surface the conflict explicitly rather than silently picking one.
- **Pushing back** — state concern concretely, share missing information, propose alternative, defer to user.
- **Chesterton's Fence** — before removing or changing anything, articulate why it exists. Prove it's unused before touching.

### State File Paths

- Investigations: `agents/investigations/`
- Session memory / handoffs: `agents/memory/`
- Scratch / disposable analysis: `scratch/`
<!-- END DEFENSIVE-PROTOCOL-V2 -->
BLOCK_EOF
}

if [[ ! -f "$CLAUDE_MD" ]]; then
  _claude_md_block > "$CLAUDE_MD"
  printf '==> CLAUDE.md: created with Active-Rules block\n'
elif grep -qF "$SENTINEL_BEGIN" "$CLAUDE_MD"; then
  printf '==> CLAUDE.md: Active-Rules block already present\n'
else
  printf '\n' >> "$CLAUDE_MD"
  _claude_md_block >> "$CLAUDE_MD"
  printf '==> CLAUDE.md: Active-Rules block appended\n'
fi

# ── 6. CLAUDE.md — Over-Engineering Gate sentinel block ───────────────────────
# Separate sentinel from the dp2 block — independently idempotent.

OE_SENTINEL_BEGIN='<!-- BEGIN DP2-OVER-ENGINEERING -->'

_oe_claude_md_block() {
  cat << 'BLOCK_EOF'
<!-- BEGIN DP2-OVER-ENGINEERING -->
### Over-Engineering Gate (dp2 extension)

Loaded rule: `.claude/rules/defensive-protocol-v2-over-engineering.md`

- **Pre-build reminder** fires on `implement`/`build`/`develop`/`add a`/`write a` — injects: "Before building: run the 3-clause discriminator; default minimal; justify every addition."
<!-- END DP2-OVER-ENGINEERING -->
BLOCK_EOF
}

if grep -qF "$OE_SENTINEL_BEGIN" "$CLAUDE_MD"; then
  printf '==> CLAUDE.md: over-engineering block already present\n'
else
  printf '\n' >> "$CLAUDE_MD"
  _oe_claude_md_block >> "$CLAUDE_MD"
  printf '==> CLAUDE.md: over-engineering block appended\n'
fi

# ── Done ──────────────────────────────────────────────────────────────────────

printf '\n'
printf '==> Defensive Protocol v2 installed into %s\n' "$TARGET"
printf '==> Restart Claude Code in the target repo to pick up changes.\n'
ic_finish
