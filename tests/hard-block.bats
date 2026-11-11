#!/usr/bin/env bats
# tests/hard-block.bats — scripts/defensive-protocol/hooks/hard-block.sh against a
# temporary fixture tree and the case table tests/fixtures/hard-block-cases.tsv.
# Run: bats tests/hard-block.bats  (from project root)
# Requires: bats-core, jq, python3

REPO="$(cd "$BATS_TEST_DIRNAME/.." && pwd)"
HOOK="$REPO/scripts/defensive-protocol/hooks/hard-block.sh"
CASES="$BATS_TEST_DIRNAME/fixtures/hard-block-cases.tsv"

setup() {
  WS="$(mktemp -d)"
  WS="$(cd "$WS" && pwd -P)"
  mkdir -p "$WS/.claude" "$WS/config/prod-a" "$WS/config/dev-a" "$WS/mirror/config/prod-a" "$WS/scripts" "$WS/live"
  printf 'echo deploy\n' > "$WS/scripts/deploy.sh"
  printf 'a = 1\n' > "$WS/config/prod-a/x.tfvars"
  printf 'a = 1\n' > "$WS/config/dev-a/x.tfvars"
  cat > "$WS/.claude/toolkit.config.json" <<'JSON'
{
  "hardBlock": {
    "protectedPaths": ["config/prod-*"],
    "protectedPathExemptions": ["mirror/config/prod-*"],
    "wrapperScripts": ["scripts/deploy.sh"],
    "controlMatrix": "docs/control-matrix.md"
  }
}
JSON
}

teardown() {
  rm -rf "$WS"
}

# run_hook TOOL TEXT [CWD] — TEXT is the command (Bash) or file path (others)
run_hook() {
  local tool="$1" text="$2" cwd="${3:-$WS}" payload
  if [[ "$tool" == "Bash" ]]; then
    payload="$(jq -nc --arg t "$tool" --arg c "$text" --arg d "$cwd" '{tool_name:$t, tool_input:{command:$c}, cwd:$d}')"
  else
    payload="$(jq -nc --arg t "$tool" --arg c "$text" --arg d "$cwd" '{tool_name:$t, tool_input:{file_path:$c}, cwd:$d}')"
  fi
  run env CLAUDE_PROJECT_DIR="$WS" bash "$HOOK" <<< "$payload"
}

@test "case table: every row returns its expected exit code" {
  local rc tool text label n=0 bad=0 cmd
  while IFS=$'\t' read -r rc tool text label; do
    [[ -z "$rc" || "$rc" == \#* ]] && continue
    cmd="$(jq -r . <<< "$text")"
    cmd="${cmd//@ROOT@/$WS}"
    run_hook "$tool" "$cmd"
    n=$((n + 1))
    if [[ "$status" -ne "$rc" ]]; then
      bad=$((bad + 1))
      printf 'UNEXPECTED rc=%s (want %s): %s  [%s]\n' "$status" "$rc" "$label" "$cmd" >&3
    fi
  done < "$CASES"
  printf '# %d cases\n' "$n" >&3
  [ "$n" -ge 205 ]
  [ "$bad" -eq 0 ]
}

@test "block message names the rule and the control matrix" {
  run_hook Bash "git push --force"
  [ "$status" -eq 2 ]
  [[ "$output" == *"BLOCKED by hard-block: git force-push"* ]]
  [[ "$output" == *"docs/control-matrix.md"* ]]
}

@test "empty input fails closed" {
  run env CLAUDE_PROJECT_DIR="$WS" bash "$HOOK" < /dev/null
  [ "$status" -eq 2 ]
}

@test "unparseable input fails closed" {
  run env CLAUDE_PROJECT_DIR="$WS" bash "$HOOK" <<< 'not json'
  [ "$status" -eq 2 ]
}

@test "an edit resolves a relative path against the payload cwd" {
  run_hook Edit "prod-a/x.tfvars" "$WS/config"
  [ "$status" -eq 2 ]
  run_hook Edit "dev-a/x.tfvars" "$WS/config"
  [ "$status" -eq 0 ]
}

@test "malformed config: Bash and other edits blocked, editing the config itself allowed" {
  printf '{ "hardBlock": ' > "$WS/.claude/toolkit.config.json"
  run_hook Bash "ls"
  [ "$status" -eq 2 ]
  [[ "$output" == *"toolkit.config.json"* ]]
  run_hook Edit "config/dev-a/x.tfvars"
  [ "$status" -eq 2 ]
  run_hook Edit ".claude/toolkit.config.json"
  [ "$status" -eq 0 ]
  run_hook Write "$WS/.claude/toolkit.config.json"
  [ "$status" -eq 0 ]
}

@test "a config with a wrong-typed key is malformed" {
  printf '{"hardBlock":{"protectedPaths":"config/prod-*"}}' > "$WS/.claude/toolkit.config.json"
  run_hook Bash "ls"
  [ "$status" -eq 2 ]
}

@test "no config: defaults still block IaC mutation and force-push, nothing else" {
  rm -f "$WS/.claude/toolkit.config.json"
  run_hook Bash "terraform apply"
  [ "$status" -eq 2 ]
  run_hook Bash "git push -f"
  [ "$status" -eq 2 ]
  run_hook Bash "rm config/prod-a/x"
  [ "$status" -eq 0 ]
}

@test "missing parser fails closed" {
  local d
  d="$(mktemp -d)"
  cp "$HOOK" "$d/hard-block.sh"
  run env CLAUDE_PROJECT_DIR="$WS" bash "$d/hard-block.sh" <<< '{"tool_name":"Bash","tool_input":{"command":"ls"}}'
  rm -rf "$d"
  [ "$status" -eq 2 ]
  [[ "$output" == *"missing"* ]]
}

@test "installed copy finds the project config without CLAUDE_PROJECT_DIR, from a subdirectory" {
  bash "$REPO/scripts/defensive-protocol/install.sh" "$WS" >/dev/null
  local payload
  payload="$(jq -nc --arg d "$WS/config" '{tool_name:"Bash", tool_input:{command:"rm prod-a/x"}, cwd:$d}')"
  run bash -c "cd '$WS/config' && env -u CLAUDE_PROJECT_DIR bash '$WS/scripts/defensive-protocol/hooks/hard-block.sh'" <<< "$payload"
  [ "$status" -eq 2 ]
  # the specific protected-path reason proves the config was found (not a generic fail-closed)
  [[ "$output" == *"non-read-only command (rm) touching a protected path"* ]]
  run bash -c "cd '$WS/config' && env -u CLAUDE_PROJECT_DIR bash '$WS/scripts/defensive-protocol/hooks/high-risk-gate.sh'" \
    <<< '{"tool_name":"Bash","tool_input":{"command":"git push -f"}}'
  [ "$status" -eq 0 ]
  [[ "$output" == *"git push with force/delete flag"* ]]
}

@test "NotebookEdit with notebook_path into a protected path is blocked" {
  local payload
  payload="$(jq -nc --arg d "$WS" '{tool_name:"NotebookEdit", tool_input:{notebook_path:"config/prod-a/n.ipynb"}, cwd:$d}')"
  run env CLAUDE_PROJECT_DIR="$WS" bash "$HOOK" <<< "$payload"
  [ "$status" -eq 2 ]
}

@test "a wrong-typed payload fails closed" {
  run env CLAUDE_PROJECT_DIR="$WS" bash "$HOOK" <<< '{"tool_name":"Bash","tool_input":{"command":1}}'
  [ "$status" -eq 2 ]
  [[ "$output" == *"failing closed"* ]]
}

@test "listing the config file in protectedPaths protects it from deletion" {
  jq '.hardBlock.protectedPaths += [".claude/toolkit.config.json"]' "$WS/.claude/toolkit.config.json" > "$WS/c.json"
  mv "$WS/c.json" "$WS/.claude/toolkit.config.json"
  run_hook Bash "rm .claude/toolkit.config.json"
  [ "$status" -eq 2 ]
  run_hook Bash "cat .claude/toolkit.config.json"
  [ "$status" -eq 0 ]
}

@test "protectedPaths anchoring: /x is project-rooted, //x is absolute" {
  local abs; abs="$(mktemp -d)"; abs="$(cd "$abs" && pwd -P)"
  jq --arg a "/$abs/*" '.hardBlock.protectedPaths = ["/config/prod-*", $a]' "$WS/.claude/toolkit.config.json" > "$WS/c.json"
  mv "$WS/c.json" "$WS/.claude/toolkit.config.json"
  run_hook Bash "rm config/prod-a/x.tfvars"
  [ "$status" -eq 2 ]
  run_hook Bash "rm $abs/file"
  [ "$status" -eq 2 ]
  run_hook Bash "rm /config/prod-a/x.tfvars"
  rm -rf "$abs"
  [ "$status" -eq 0 ]
}

@test "an explicit empty iacBinaries list switches the IaC rule off; force-push stays" {
  jq '.hardBlock.iacBinaries = []' "$WS/.claude/toolkit.config.json" > "$WS/c.json"
  mv "$WS/c.json" "$WS/.claude/toolkit.config.json"
  run_hook Bash "terraform apply"
  [ "$status" -eq 0 ]
  run_hook Bash "git push --force"
  [ "$status" -eq 2 ]
}
