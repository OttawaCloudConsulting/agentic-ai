#!/usr/bin/env bash
# shellcheck disable=SC2016
# The hook commands intentionally embed a literal $CLAUDE_PROJECT_DIR: it must
# reach settings.json unexpanded so Claude Code resolves it at hook runtime, not
# to this installer's environment at install time.
set -euo pipefail

# scripts/claude-toolkit/install.sh
# Idempotent installer for the Claude Code toolkit (scripts + hooks + project skills).
#
# Installs into a target Claude Code project:
#   - Helper scripts       -> <target>/.claude/scripts/
#   - Tool hooks (node)    -> <target>/.claude/hooks/
#   - Gated project suite  -> <target>/.claude/skills/        (flattened — see below)
#   - architecture-doc, research skills -> <target>/.claude/skills/
#   - Subagents            -> <target>/.claude/agents/        (from subagents/; --no-agents skips)
#   - Hook entries         -> <target>/.claude/settings.json  (jq-merged, versioned markers)
#   - Git/review guidance  -> <target>/CLAUDE.md              (sentinel-guarded)
#   - Base branch pin      -> <target>/.cc-base-branch        (only with --base-branch, only if absent)
#   - Install manifest     -> <target>/.claude/.toolkit-manifest.json
#   - Project config       -> <target>/.claude/toolkit.config.json (created once, never overwritten)
#
# Usage:
#   bash scripts/claude-toolkit/install.sh [--base-branch NAME] [--no-skills] [--no-agents]
#                                          [--accept-local|--force] [--with claude-md-gate]
#                                          [--with narrative-hook]
#                                          <target-repo-path>
#
# Local edits are never overwritten: a file changed since it was installed is
#   kept, the new upstream version is written beside it as <file>.upstream, and
#   the installer exits 3. --accept-local keeps the local versions (recorded, so
#   later upgrades keep them too); --force overwrites them. See
#   scripts/lib/install-common.sh and docs/OVERLAYS.md.
#
# Skill layout: this library nests the suite as skills/project/<sub>/ for
#   authoring, but Claude Code resolves a slash command from the skill
#   directory's own name. The orchestrator invokes its sub-skills as bare
#   commands (/build, /define, ...) and each SKILL.md declares a bare `name:`,
#   so the sub-skills are FLATTENED on install:
#     skills/project/SKILL.md + references/  ->  .claude/skills/project/
#     skills/project/build/                  ->  .claude/skills/build/
#     skills/project/define/                 ->  .claude/skills/define/   (etc.)
#   This matches the layout proven in the source consumer repo.
#
# Prerequisites (hard): jq, node  — the hooks are node scripts, so node is a hard
#   prereq here (a deliberate extension of the defensive-protocol installer idiom).
# Optional runtime deps (warn only): markdownlint-cli2 (lint-md-on-edit hook),
#   codex + GNU timeout (codex-review.sh).
# Idempotent: re-running produces no changes. Existing UNMARKED entries that
#   already invoke these hook scripts (in settings.json or settings.local.json)
#   are migrated to the marker format instead of being duplicated.
# Never sets the executable bit — invoke everything via `bash <script>`.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
SKILLS_SRC="$REPO_ROOT/skills/project"
# Sub-skills of the gated suite, flattened to top level on install.
PROJECT_SUBSKILLS=(build define design milestone plan-feature spike)

# The shared install library lives outside this directory. A copy of
# scripts/claude-toolkit/ taken on its own cannot protect local edits, so it
# refuses to install rather than silently overwriting.
COMMON="$REPO_ROOT/scripts/lib/install-common.sh"
if [[ ! -f "$COMMON" ]]; then
  printf 'ERROR: %s not found.\n' "$COMMON" >&2
  printf '       Run this installer from a full checkout of the library.\n' >&2
  exit 1
fi
# shellcheck source-path=SCRIPTDIR source=../lib/install-common.sh
source "$COMMON"

# ── Prerequisites ─────────────────────────────────────────────────────────────

if ! command -v jq >/dev/null 2>&1; then
  printf 'ERROR: jq is required but not found in PATH.\n' >&2
  printf '       macOS:  brew install jq\n' >&2
  printf '       Debian: sudo apt-get install jq\n' >&2
  exit 1
fi

if ! command -v node >/dev/null 2>&1; then
  printf 'ERROR: node is required but not found in PATH (the hooks are node scripts).\n' >&2
  printf '       macOS:  brew install node\n' >&2
  printf '       Other:  https://nodejs.org/\n' >&2
  exit 1
fi

command -v markdownlint-cli2 >/dev/null 2>&1 \
  || printf 'WARN: markdownlint-cli2 not found — the lint-md-on-edit hook will be a silent no-op until installed (npm i -g markdownlint-cli2).\n' >&2
command -v codex >/dev/null 2>&1 \
  || printf 'WARN: codex CLI not found — codex-review.sh will not run until installed.\n' >&2

# ── Arguments ─────────────────────────────────────────────────────────────────

USAGE='Usage: bash scripts/claude-toolkit/install.sh [--base-branch NAME] [--no-skills] [--no-agents] [--accept-local|--force]
         [--with claude-md-gate] [--with narrative-hook] <target-repo-path>'
BASE_BRANCH=""
TARGET_INPUT=""
WITH_SKILLS=1
WITH_AGENTS=1
WITH=" "
while [[ $# -gt 0 ]]; do
  if ic_parse_mode_flag "$1"; then shift; continue; fi
  case "$1" in
    --with)
      [[ $# -ge 2 ]] || { printf 'ERROR: --with requires a value.\n' >&2; exit 1; }
      [[ "$2" == "claude-md-gate" || "$2" == "narrative-hook" ]] \
        || { printf 'ERROR: --with takes claude-md-gate or narrative-hook.\n' >&2; exit 1; }
      WITH="$WITH$2 "; shift 2 ;;
    --base-branch)
      [[ $# -ge 2 ]] || { printf 'ERROR: --base-branch requires a value.\n' >&2; exit 1; }
      BASE_BRANCH="$2"; shift 2 ;;
    --no-skills)
      WITH_SKILLS=0; shift ;;
    --no-agents)
      WITH_AGENTS=0; shift ;;
    -*)
      printf 'ERROR: Unknown option: %s\n' "$1" >&2
      printf '%s\n' "$USAGE" >&2
      exit 1 ;;
    *)
      if [[ -n "$TARGET_INPUT" ]]; then
        printf '%s\n' "$USAGE" >&2
        exit 1
      fi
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
SCRIPTS_DST="$TARGET/.claude/scripts"
HOOKS_DST="$TARGET/.claude/hooks"
SKILLS_DST="$TARGET/.claude/skills"
SETTINGS="$TARGET/.claude/settings.json"
CLAUDE_MD="$TARGET/CLAUDE.md"

# A full checkout without the skills tree (a partial clone) still installs
# scripts and hooks rather than failing the whole install.
if [[ "$WITH_SKILLS" -eq 1 && ! -d "$SKILLS_SRC" ]]; then
  printf 'WARN: %s not found — installing scripts and hooks only.\n' "$SKILLS_SRC" >&2
  WITH_SKILLS=0
fi

printf '==> Installing Claude Code toolkit into %s\n' "$TARGET"

# Manifest, config, temp-file cleanup (one EXIT trap, set by ic_init).
ic_init "$TARGET" "claude-toolkit" "$REPO_ROOT"
ic_ensure_config

# ── 1. Directories ────────────────────────────────────────────────────────────

mkdir -p "$SCRIPTS_DST" "$HOOKS_DST"
if [[ "$WITH_SKILLS" -eq 1 ]]; then
  mkdir -p "$SKILLS_DST"
  printf '==> Dirs:  .claude/scripts/  .claude/hooks/  .claude/skills/\n'
else
  printf '==> Dirs:  .claude/scripts/  .claude/hooks/\n'
fi

# ── 2. File copy (scripts + hooks) ───────────────────────────────────────────
# Each file goes through ic_install_file: added / updated / unchanged, or kept
# with a <file>.upstream beside it when it was edited locally (exit 3 at the end).

for f in gcommit branch-sync.sh codex-review.sh run-quiet.sh state-status.sh check.sh verify-claude-md.sh; do
  ic_install_file "scripts/claude-toolkit/$f" "$SCRIPTS_DST/$f" "Script"
done
for f in block-heredoc-commit.js lint-md-on-edit.js; do
  ic_install_file "scripts/claude-toolkit/hooks/$f" "$HOOKS_DST/$f" "Hook"
done

# ── 2b. Skill copy (gated project suite, flattened) ──────────────────────────
# Per-file overlay: files present in the target but absent upstream are left
# alone, so a consumer's local additions survive an upgrade. A stale file from
# an older version is therefore not pruned.

if [[ "$WITH_SKILLS" -eq 1 ]]; then
  # Orchestrator: SKILL.md + its own resource dirs, WITHOUT the nested
  # sub-skills (those are installed flattened, below).
  ic_install_dir "skills/project" "$SKILLS_DST/project" "project" "${PROJECT_SUBSKILLS[@]}"

  for sub in "${PROJECT_SUBSKILLS[@]}"; do
    if [[ ! -d "$SKILLS_SRC/$sub" ]]; then
      printf 'ERROR: Expected sub-skill missing from the library: %s\n' "$SKILLS_SRC/$sub" >&2
      exit 1
    fi
    ic_install_dir "skills/project/$sub" "$SKILLS_DST/$sub" "$sub"
  done

  # Standalone skills that pair with the suite: /architecture-doc reads the design
  # templates from the sibling .claude/skills/design/, and /research is its companion.
  for extra in architecture-doc research; do
    ic_install_dir "skills/$extra" "$SKILLS_DST/$extra" "$extra"
  done
fi

# ── 2c. Subagents (frontmatter-defined, spawned by subagent_type) ─────────────
# Source directory is subagents/ (agents/ is the defensive-protocol runtime state
# directory). Per-agent frontmatter overrides: toolkit.config.json -> agents.<name>.

if [[ "$WITH_AGENTS" -eq 1 && -d "$REPO_ROOT/subagents" ]]; then
  AGENTS_DST="$TARGET/.claude/agents"
  mkdir -p "$AGENTS_DST"
  for a in "$REPO_ROOT"/subagents/*.md; do
    [[ -f "$a" ]] || continue
    name="$(basename "$a" .md)"
    ic_install_file "subagents/$name.md" "$AGENTS_DST/$name.md" "Agent" "$(ic_config_obj agents "$name")"
  done
fi

# ── 3. settings.json — validate / create ─────────────────────────────────────

ic_settings_ensure "$SETTINGS"
[[ -f "$TARGET/.claude/settings.local.json" ]] && ic_settings_ensure "$TARGET/.claude/settings.local.json"

# ── 4. Merge hook entries (idempotent, versioned markers) ─────────────────────
# Each hook command embeds a marker as its first line; the idempotency check
# scans settings.json AND settings.local.json for that marker. Entries that
# invoke the same hook SCRIPT without the marker (hand-wired installs that
# predate this installer) are migrated in the file where they live, so
# re-installation never duplicates a hook.

# PreToolUse / Bash: deny heredoc & multi-line -m commits, steer to gcommit
ic_merge_hook \
  "# cc-toolkit-heredoc-block v1" \
  "PreToolUse" "Bash" \
  '# cc-toolkit-heredoc-block v1
node "$CLAUDE_PROJECT_DIR/.claude/hooks/block-heredoc-commit.js"' \
  5 "Checking commit style..." \
  "block-heredoc-commit.js" \
  "block-heredoc-commit (PreToolUse/Bash)"

# PostToolUse / Edit|Write: markdownlint --fix on edited markdown
ic_merge_hook \
  "# cc-toolkit-lint-md v1" \
  "PostToolUse" "Edit|Write" \
  '# cc-toolkit-lint-md v1
node "$CLAUDE_PROJECT_DIR/.claude/hooks/lint-md-on-edit.js"' \
  15 "Formatting markdown..." \
  "lint-md-on-edit.js" \
  "lint-md-on-edit (PostToolUse/Edit|Write)"

# Optional (--with narrative-hook): SessionEnd — fork the ending session to file a narrative.
# Installs the narrative skill and the two hook scripts it needs.
if [[ "$WITH" == *" narrative-hook "* ]]; then
  ic_install_dir "skills/narrative" "$SKILLS_DST/narrative" "narrative"
  for f in narrative-on-session-end.sh narrative-git.sh; do
    ic_install_file "scripts/claude-toolkit/hooks/$f" "$HOOKS_DST/$f" "Hook"
  done
  ic_merge_hook \
    "# cc-toolkit-narrative v1" \
    "SessionEnd" "clear|prompt_input_exit|logout|other" \
    '# cc-toolkit-narrative v1
bash "$CLAUDE_PROJECT_DIR/.claude/hooks/narrative-on-session-end.sh"' \
    5 "" \
    ".claude/hooks/narrative-on-session-end.sh" \
    "narrative (SessionEnd)"
fi

# Optional (--with claude-md-gate): PostToolUse / Edit|Write — CLAUDE.md decay gate.
# Opt-in because it fails loudly on an existing CLAUDE.md that does not yet meet it.
if [[ "$WITH" == *" claude-md-gate "* ]]; then
  ic_merge_hook \
    "# cc-toolkit-claude-md-gate v1" \
    "PostToolUse" "Edit|Write" \
    '# cc-toolkit-claude-md-gate v1
bash "$CLAUDE_PROJECT_DIR/.claude/scripts/verify-claude-md.sh" --hook' \
    15 "Checking CLAUDE.md..." \
    ".claude/scripts/verify-claude-md.sh" \
    "claude-md-gate (PostToolUse/Edit|Write)"
fi

# ── 5. CLAUDE.md — toolkit guidance sentinel block ────────────────────────────

SENTINEL_BEGIN='<!-- BEGIN CLAUDE-TOOLKIT -->'
SENTINEL_END='<!-- END CLAUDE-TOOLKIT -->'

_claude_md_block() {
  cat << 'BLOCK_EOF'
<!-- BEGIN CLAUDE-TOOLKIT -->
## Git / Version Control (claude-toolkit)

- Commit via `bash .claude/scripts/gcommit "<subject>"` (or pipe a full message on
  stdin). Heredocs and multi-line `-m` messages are denied by the
  `block-heredoc-commit` PreToolUse hook, which steers to gcommit.
- The integration base branch resolves in this order: `$CC_BASE_BRANCH` env var →
  `.cc-base-branch` file at the repo root → the origin HEAD branch.
- After a feature branch is squash-merged, run
  `bash .claude/scripts/branch-sync.sh` to reset it onto the base branch.

## Code review & Claude tooling (claude-toolkit)

- Codex reviews go through `bash .claude/scripts/codex-review.sh` (`--diff`,
  `--staged`, `--commits A..B`, or explicit files), not a hand-rolled `codex exec`.
  `--diff` sends untracked files only with `--include-untracked`; `-C DIR` targets a
  sibling repo. Runs up to 900s: start it in the background.
  Exit 0 = PASS, 1 = FAIL, 2 = review failed (timeout/error) — never treat 2 as PASS.
- Markdown edits are auto-fixed by the `lint-md-on-edit` PostToolUse hook
  (requires `markdownlint-cli2` on PATH; silent no-op otherwise).
- `bash .claude/scripts/run-quiet.sh <cmd>` runs a noisy command and prints only
  a summary; `bash .claude/scripts/state-status.sh` digests gated-workflow state.
- Self-test the toolkit with `bash .claude/scripts/check.sh`; check this file with
  `bash .claude/scripts/verify-claude-md.sh`.
<!-- END CLAUDE-TOOLKIT -->
BLOCK_EOF
}

_has_begin=0; _has_end=0
if [[ -f "$CLAUDE_MD" ]]; then
  grep -qF "$SENTINEL_BEGIN" "$CLAUDE_MD" && _has_begin=1
  grep -qF "$SENTINEL_END"   "$CLAUDE_MD" && _has_end=1
fi

if [[ "$_has_begin" -ne "$_has_end" ]]; then
  printf 'ERROR: %s has a malformed CLAUDE-TOOLKIT sentinel block (BEGIN without END or vice versa).\n' "$CLAUDE_MD" >&2
  printf '       Repair or remove the partial block before re-running.\n' >&2
  exit 1
fi

if [[ ! -f "$CLAUDE_MD" ]]; then
  _claude_md_block > "$CLAUDE_MD"
  printf '==> CLAUDE.md: created with toolkit block\n'
elif [[ "$_has_begin" -eq 1 ]]; then
  printf '==> CLAUDE.md: toolkit block already present\n'
else
  printf '\n' >> "$CLAUDE_MD"
  _claude_md_block >> "$CLAUDE_MD"
  printf '==> CLAUDE.md: toolkit block appended\n'
fi

# ── 6. .cc-base-branch (opt-in, never overwrites) ─────────────────────────────

if [[ -n "$BASE_BRANCH" ]]; then
  CC_FILE="$TARGET/.cc-base-branch"
  if [[ ! -f "$CC_FILE" ]]; then
    printf '%s\n' "$BASE_BRANCH" > "$CC_FILE"
    printf '==> .cc-base-branch: added (%s)\n' "$BASE_BRANCH"
  else
    EXISTING="$(head -n1 "$CC_FILE" | tr -d '[:space:]')"
    if [[ "$EXISTING" == "$BASE_BRANCH" ]]; then
      printf '==> .cc-base-branch: unchanged (%s)\n' "$EXISTING"
    else
      printf 'WARN: .cc-base-branch already contains "%s" (requested "%s") — left unchanged.\n' \
        "$EXISTING" "$BASE_BRANCH" >&2
      printf '==> .cc-base-branch: unchanged (%s)\n' "$EXISTING"
    fi
  fi
fi

# ── Done ──────────────────────────────────────────────────────────────────────

printf '\n'
printf '==> Claude Code toolkit installed into %s\n' "$TARGET"
printf '==> Restart Claude Code in the target repo to pick up changes.\n'
ic_finish
