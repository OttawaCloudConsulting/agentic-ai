#!/usr/bin/env bash
# drift.sh — report how a consumer workspace's installed toolkit files differ from this library.
#
# Usage: bash scripts/claude-toolkit/drift.sh [--quiet] <workspace>
#
# Run it from the library checkout; it reads the workspace and never writes to it.
# Every file under the installer-owned directories is classified:
#   current          identical to what a reinstall would write now: the library's
#                    working-tree source with the workspace's configured frontmatter
#                    overrides applied
#   stale            identical to an older committed version of the source
#                    (the matching commit is shown) — safe to upgrade
#   accepted-local   edited, and accepted with --accept-local (manifest)
#   modified         edited locally — an upgrade keeps it and writes <file>.upstream
#   unknown          no counterpart in the library (the workspace's own file) —
#                    informational only
# and these layout problems are flagged:
#   nested-skill     a SKILL.md more than one level below .claude/skills/ (never discovered)
#   rule-backup      .claude/rules/*.original.md or *.bak.md (every .md there loads)
#   name-mismatch    a skill whose frontmatter name differs from its directory name
#
# Exit: 0 clean (only current, accepted-local or unknown), 1 any stale, modified
# or flagged file, 2 usage error.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
LIB_ROOT="$(cd "$HERE/../.." && pwd)"
COMMON="$LIB_ROOT/scripts/lib/install-common.sh"
[[ -f "$COMMON" ]] || { echo "drift: $COMMON not found — run from the library checkout" >&2; exit 2; }
# shellcheck source-path=SCRIPTDIR source=../lib/install-common.sh
source "$COMMON"

QUIET=0
WS=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --quiet) QUIET=1; shift ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    -*) echo "drift: unknown option $1" >&2; exit 2 ;;
    *) [[ -z "$WS" ]] || { echo "drift: one workspace only" >&2; exit 2; }; WS="$1"; shift ;;
  esac
done
[[ -n "$WS" && -d "$WS" ]] || { echo "Usage: bash scripts/claude-toolkit/drift.sh [--quiet] <workspace>" >&2; exit 2; }
WS="$(cd "$WS" && pwd)"
command -v jq >/dev/null 2>&1 || { echo "drift: jq is required" >&2; exit 2; }

ic_lib_init "$LIB_ROOT"
IC_CONFIG="$WS/.claude/toolkit.config.json"   # read for frontmatter overrides only
RENDER="$(mktemp -d "${TMPDIR:-/tmp}/drift-render.XXXXXX")" || exit 2
trap 'rm -rf "$RENDER"' EXIT
MANIFEST="$WS/.claude/.toolkit-manifest.json"
[[ -f "$MANIFEST" ]] && ! jq empty "$MANIFEST" >/dev/null 2>&1 && MANIFEST=""

PROJECT_SUBSKILLS=" build define design milestone plan-feature spike "

# source_for REL — print the library-relative source of an installed path, or nothing.
source_for() {
  local rel="$1" src="" rest name
  if [[ -n "$MANIFEST" && -f "$MANIFEST" ]]; then
    src="$(jq -r --arg p "$rel" '.files[$p].source_path // empty' "$MANIFEST")"
    if [[ -n "$src" ]]; then printf '%s' "$src"; return; fi
  fi
  case "$rel" in
    .claude/scripts/*)  src="scripts/claude-toolkit/${rel#.claude/scripts/}" ;;
    .claude/hooks/*)    src="scripts/claude-toolkit/hooks/${rel#.claude/hooks/}" ;;
    .claude/rules/*)    src="rules/${rel#.claude/rules/}" ;;
    .claude/agents/*)   src="subagents/${rel#.claude/agents/}" ;;
    .claude/commands/*) src="commands/${rel#.claude/commands/}" ;;
    scripts/defensive-protocol/*) src="$rel" ;;
    .claude/skills/*)
      rest="${rel#.claude/skills/}"; name="${rest%%/*}"
      if [[ "$PROJECT_SUBSKILLS" == *" $name "* ]]; then
        src="skills/project/$rest"
      elif [[ "$name" == "project" ]]; then
        src="skills/project/${rest#project/}"
        # a sub-skill nested under project/ maps to its own source too
      else
        src="skills/$rest"
      fi ;;
  esac
  [[ -n "$src" && -f "$IC_LIB/$src" ]] && printf '%s' "$src"
}

N_CURRENT=0; N_STALE=0; N_MOD=0; N_ACC=0; N_UNK=0; N_FLAG=0
report() {  # STATUS PATH [DETAIL]
  local st="$1" p="$2" d="${3:-}"
  case "$st" in
    current) N_CURRENT=$((N_CURRENT + 1)); [[ "$QUIET" -eq 1 ]] && return ;;
    unknown) N_UNK=$((N_UNK + 1)); [[ "$QUIET" -eq 1 ]] && return ;;
    stale) N_STALE=$((N_STALE + 1)) ;;
    modified) N_MOD=$((N_MOD + 1)) ;;
    accepted-local) N_ACC=$((N_ACC + 1)) ;;
    *) N_FLAG=$((N_FLAG + 1)) ;;
  esac
  printf '%-15s %s%s\n' "$st" "$p" "${d:+  ($d)}"
}

# expected_hash REL SRC — hash of what the installer would write now: the source with the
# frontmatter overrides currently configured in the workspace (rendered in a temp dir).
expected_hash() {
  local rel="$1" src="$2" ov="" name
  case "$rel" in
    .claude/skills/*/SKILL.md) name="${rel#.claude/skills/}"; ov="$(ic_config_obj skillFrontmatter "${name%%/*}")" ;;
    .claude/agents/*.md)       name="${rel#.claude/agents/}"; ov="$(ic_config_obj agents "${name%.md}")" ;;
  esac
  if [[ -z "$ov" ]]; then ic_hash "$IC_LIB/$src"; return; fi
  cp "$IC_LIB/$src" "$RENDER/f"
  ic_apply_frontmatter "$RENDER/f" "$ov" >/dev/null 2>&1 || { ic_hash "$IC_LIB/$src"; return; }
  ic_hash "$RENDER/f"
}

classify() {  # REL — the same decision as ic_install_file in scripts/lib/install-common.sh
  local rel="$1" src cur src_hash expected entry="" state="" written="" accepted=""
  src="$(source_for "$rel")"
  if [[ -z "$src" ]]; then report unknown "$rel"; return; fi
  cur="$(ic_hash "$WS/$rel")"
  src_hash="$(ic_hash "$IC_LIB/$src")"
  expected="$(expected_hash "$rel" "$src")"
  if [[ -n "$MANIFEST" && -f "$MANIFEST" ]]; then
    entry="$(jq -c --arg p "$rel" '.files[$p] // empty' "$MANIFEST")"
    if [[ -n "$entry" ]]; then
      state="$(jq -r '.state // "installed"' <<< "$entry")"
      written="$(jq -r '.written_sha256 // ""' <<< "$entry")"
      accepted="$(jq -r '.accepted_sha256 // ""' <<< "$entry")"
    fi
  fi
  # what a reinstall would write now == what is there: nothing to do
  if [[ "$cur" == "$expected" ]]; then report current "$rel"; return; fi
  if [[ "$state" == "accepted-local" ]]; then
    if [[ "$cur" == "$accepted" ]]; then report accepted-local "$rel"; else report modified "$rel" "edited again after --accept-local"; fi
    return
  fi
  if [[ -n "$entry" ]]; then
    if [[ "$cur" == "$written" ]]; then
      report stale "$rel" "source or configured overrides changed since install"
    else
      report modified "$rel"
    fi
    return
  fi
  # No manifest entry: a hand-copied install. The raw source or git history decides.
  if [[ "$cur" == "$src_hash" ]]; then
    report stale "$rel" "upstream source without the configured frontmatter overrides"
    return
  fi
  if ic_historical_match "$src" "$cur"; then
    report stale "$rel" "matches $(git -C "$IC_LIB" log -1 --format='%h %cs' "$IC_MATCH_COMMIT")"
    return
  fi
  report modified "$rel"
}

DIRS=(.claude/scripts .claude/hooks .claude/skills .claude/rules .claude/agents .claude/commands scripts/defensive-protocol)
for d in "${DIRS[@]}"; do
  [[ -d "$WS/$d" ]] || continue
  while IFS= read -r -d '' f; do
    rel="${f#"$WS"/}"
    case "$rel" in *.upstream) continue ;; esac
    classify "$rel"
  done < <(find "$WS/$d" -type f -print0 | LC_ALL=C sort -z)
done

# Layout flags
if [[ -d "$WS/.claude/skills" ]]; then
  while IFS= read -r -d '' f; do
    report nested-skill "${f#"$WS"/}" "more than one level below .claude/skills/; never discovered"
  done < <(find "$WS/.claude/skills" -mindepth 3 -name SKILL.md -print0 | LC_ALL=C sort -z)
  for f in "$WS"/.claude/skills/*/SKILL.md; do
    [[ -f "$f" ]] || continue
    dir="$(basename "$(dirname "$f")")"
    name="$(awk 'NR==1 && $0!="---" {exit} NR>1 && /^---[ \t]*$/ {exit} NR>1 && /^name:/ {sub(/^name:[ \t]*/, ""); gsub(/["\047]/, ""); print; exit}' "$f")"
    if [[ -n "$name" && "$name" != "$dir" ]]; then
      report name-mismatch "${f#"$WS"/}" "frontmatter name '$name'"
    fi
  done
fi
if [[ -d "$WS/.claude/rules" ]]; then
  while IFS= read -r -d '' f; do
    report rule-backup "${f#"$WS"/}" "loads every session"
  done < <(find "$WS/.claude/rules" -type f \( -name '*.original.md' -o -name '*.bak.md' \) -print0 | LC_ALL=C sort -z)
fi

printf '\nSUMMARY: current=%d stale=%d modified=%d accepted-local=%d unknown=%d flagged=%d\n' \
  "$N_CURRENT" "$N_STALE" "$N_MOD" "$N_ACC" "$N_UNK" "$N_FLAG"
[[ $((N_STALE + N_MOD + N_FLAG)) -eq 0 ]]
