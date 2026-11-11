#!/usr/bin/env bats
# tests/orchestration.bats — subagents, orchestrator commands and their install layout
# (agents, orchestrator commands, delegation rule).
# Run: bats tests/orchestration.bats  (from project root)
# Requires: bats-core, jq, node, python3, git

REPO="$(cd "$BATS_TEST_DIRNAME/.." && pwd)"
TK="$REPO/scripts/claude-toolkit/install.sh"
AGENTS=(investigator feature-planner feature-implementer architecture-scanner architecture-synthesizer
        research-analyst research-redteam over-engineering-reviewer)
ORCHESTRATORS=(commands/investigate.md commands/start-feature-auto.md
               skills/architecture-doc/SKILL.md skills/research/SKILL.md)

setup() { TARGET="$(mktemp -d)"; }
teardown() { rm -rf "$TARGET"; }

# frontmatter KEY FILE — value of a top-level frontmatter key
frontmatter() {
  awk -v k="$1" 'NR==1 && $0!="---" {exit} NR>1 && /^---[ \t]*$/ {exit}
                 NR>1 && index($0, k":")==1 {sub("^" k ":[ \t]*", ""); print; exit}' "$2"
}

@test "every shipped agent exists, and its name equals its file name" {
  local a
  for a in "${AGENTS[@]}"; do
    [ -f "$REPO/subagents/$a.md" ] || { echo "missing subagents/$a.md" >&2; return 1; }
    [ "$(frontmatter name "$REPO/subagents/$a.md")" = "$a" ] || { echo "name mismatch: $a" >&2; return 1; }
  done
  [ "$(ls "$REPO"/subagents/*.md | wc -l)" -eq "${#AGENTS[@]}" ]
}

@test "agent frontmatter uses only documented keys" {
  local f bad
  for f in "$REPO"/subagents/*.md; do
    bad="$(awk 'NR==1 {next} /^---[ \t]*$/ {exit} /^[A-Za-z]/ {sub(/:.*/, ""); print}' "$f" \
      | grep -vxE 'name|description|tools|disallowedTools|model|effort|color|omitClaudeMd|isolation|permissionMode|mcpServers|maxTurns|skills|hooks|memory' || true)"
    [ -z "$bad" ] || { echo "$f: undocumented keys: $bad" >&2; return 1; }
  done
}

@test "the implementer does not set permissionMode" {
  [ -z "$(frontmatter permissionMode "$REPO/subagents/feature-implementer.md")" ]
}

@test "no agent source file is ignored by git" {
  run git -C "$REPO" check-ignore "$REPO"/subagents/*.md
  [ "$status" -eq 1 ]
}

@test "the four orchestrators spawn named agents, never general-purpose" {
  local f
  for f in "${ORCHESTRATORS[@]}"; do
    # a mention that forbids substituting general-purpose is fine; a spawn is not
    ! grep -n 'general-purpose' "$REPO/$f" | grep -v 'substitute' || { echo "general-purpose spawn in $f" >&2; return 1; }
  done
}

@test "every custom subagent_type named in commands and skills is a shipped agent" {
  local t
  while IFS= read -r t; do
    case "$t" in
      general-purpose|Explore|Plan|statusline-setup|claude-code-guide|*:*) continue ;;
    esac
    [ -f "$REPO/subagents/$t.md" ] || { echo "unknown subagent_type: $t" >&2; return 1; }
  done < <(grep -rhoE 'subagent_type[`"]?[:=][ ]*[`"]?[A-Za-z0-9:_-]+' "$REPO/commands" "$REPO/skills" \
           | sed -E 's/.*[:=][ ]*[`"]?//' | sort -u)
}

@test "every Codex call in the orchestrators goes through the wrapper, in the orchestrator" {
  ! grep -n 'codex exec\|codex review' "$REPO"/subagents/*.md
  local f
  for f in "${ORCHESTRATORS[@]}"; do
    # no command line inside a fenced block runs codex directly
    ! awk '/^[ \t]*```/ {inb = !inb; next} inb && /^[ \t]*codex[ \t]/ {print FILENAME ":" NR ": " $0; found = 1} END {exit !found}' \
      "$REPO/$f" || { echo "direct codex call in $f" >&2; return 1; }
  done
  grep -q 'bash .claude/scripts/codex-review.sh' "$REPO/commands/investigate.md"
  grep -q 'bash .claude/scripts/codex-review.sh' "$REPO/commands/start-feature-auto.md"
}

@test "every key an orchestrator passes at spawn is read by the agent" {
  local pair agent key
  for pair in \
    "feature-planner:feature progress_path prd_path architecture_path header_constraints" \
    "feature-implementer:scope files requirements acceptance_criteria key_decisions architecture_path checks" \
    "investigator:investigation_file round env_profile env_account codex_findings action_result"; do
    agent="${pair%%:*}"
    for key in ${pair#*:}; do
      grep -q "\`$key\`" "$REPO/subagents/$agent.md" || { echo "$agent does not read $key" >&2; return 1; }
    done
  done
  for key in header_constraints checks; do grep -q "\`$key\`" "$REPO/commands/start-feature-auto.md"; done
  # docs/AGENTS.md documents the same contracts
  for key in header_constraints checks HEURISTICS_PATH TEMPLATE_PATH AUDIT_RULES_PATH investigation_file codex_findings action_result; do
    grep -q "\`$key\`" "$REPO/docs/AGENTS.md" || { echo "docs/AGENTS.md does not document $key" >&2; return 1; }
  done
}

@test "an installed architecture-doc names no library path, and every reference it names exists" {
  bash "$TK" "$TARGET" >/dev/null
  local d="$TARGET/.claude/skills/architecture-doc" ref
  ! grep -rn 'skills/architecture-doc/\|skills/project/' "$d/SKILL.md" "$d/references" "$TARGET/.claude/agents"
  while IFS= read -r ref; do
    [ -f "$d/$ref" ] || { echo "missing $ref" >&2; return 1; }
  done < <(grep -ohE '`references/[a-z0-9-]+\.md`' "$d/SKILL.md" | tr -d '`' | sort -u)
  # <design_dir> resolves to ../design in an installed project
  [ -f "$d/../design/references/gate-2-design.md" ]
  [ -f "$d/../design/assets/architecture-template.md" ]
}

@test "a fresh install puts every agent in .claude/agents and the design skill beside architecture-doc" {
  bash "$TK" "$TARGET" >/dev/null
  local a
  for a in "${AGENTS[@]}"; do [ -f "$TARGET/.claude/agents/$a.md" ]; done
  for s in architecture-doc research design; do [ -f "$TARGET/.claude/skills/$s/SKILL.md" ]; done
  # the paths architecture-doc resolves relative to its own base directory exist in the install
  [ -f "$TARGET/.claude/skills/architecture-doc/../design/assets/architecture-template.md" ]
  [ -f "$TARGET/.claude/skills/architecture-doc/../design/references/gate-2-design.md" ]
  [ -f "$TARGET/.claude/skills/architecture-doc/references/scan-agent-prompt.md" ]
  [ -f "$TARGET/.claude/skills/research/references/research-agent.md" ]
  jq -e '.files[".claude/agents/investigator.md"].installer == "claude-toolkit"' "$TARGET/.claude/.toolkit-manifest.json" >/dev/null
}

@test "--no-agents skips the agents" {
  bash "$TK" --no-agents "$TARGET" >/dev/null
  [ ! -d "$TARGET/.claude/agents" ]
}

@test "an agents.<name> override is applied at install and recorded" {
  mkdir -p "$TARGET/.claude"
  printf '{"agents":{"feature-implementer":{"effort":"high"}}}' > "$TARGET/.claude/toolkit.config.json"
  bash "$TK" "$TARGET" >/dev/null
  [ "$(frontmatter effort "$TARGET/.claude/agents/feature-implementer.md")" = '"high"' ]
  jq -e '.files[".claude/agents/feature-implementer.md"].overrides == ["effort=\"high\""]' \
    "$TARGET/.claude/.toolkit-manifest.json" >/dev/null
}

@test "the delegation rule stays under 5 KB and names every shipped agent" {
  [ "$(wc -c < "$REPO/rules/agent-delegation.md")" -lt 5120 ]
  local a
  for a in "${AGENTS[@]}"; do grep -q "\`$a\`" "$REPO/rules/agent-delegation.md"; done
}
