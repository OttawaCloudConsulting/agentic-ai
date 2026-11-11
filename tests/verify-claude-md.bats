#!/usr/bin/env bats
# tests/verify-claude-md.bats — scripts/claude-toolkit/verify-claude-md.sh and the
# CLAUDE.workspace.md template.
# Run: bats tests/verify-claude-md.bats  (from project root)
# Requires: bats-core, jq, python3, node

REPO="$(cd "$BATS_TEST_DIRNAME/.." && pwd)"
GATE="$REPO/scripts/claude-toolkit/verify-claude-md.sh"

setup() {
  WS="$(mktemp -d)"; WS="$(cd "$WS" && pwd -P)"
  export HOME="$(mktemp -d)"   # the gate reads ~/.claude/settings.json
  mkdir -p "$WS/.claude" "$WS/docs"
  printf '{"permissions":{"deny":["Bash(git push --force*)","Bash(git add -A*)"]}}' > "$WS/.claude/settings.json"
  printf '# doc\n' > "$WS/docs/guide.md"
  cat > "$WS/CLAUDE.md" <<'MD'
# CLAUDE.md

- **Never force-push** (deny: Bash(git push --force*)).
- Read `docs/guide.md` first.
MD
}

teardown() { rm -rf "$WS" "$HOME"; }

gate() { run bash "$GATE" "$WS/CLAUDE.md"; }
hook() {  # hook FILE_PATH [CWD]
  run env CLAUDE_PROJECT_DIR="$WS" bash "$GATE" --hook \
    <<< "$(jq -nc --arg f "$1" --arg d "${2:-$WS}" '{tool_name:"Edit", tool_input:{file_path:$f}, cwd:$d}')"
}

@test "a clean CLAUDE.md passes" {
  gate
  [ "$status" -eq 0 ]
  [[ "$output" == *"decay-gate: OK"* ]]
}

@test "an uncited Never fails (CLI exit 1)" {
  printf -- '- **Never rebase shared branches**.\n' >> "$WS/CLAUDE.md"
  gate
  [ "$status" -eq 1 ]
  [[ "$output" == *"cites no deny"* ]]
}

@test "an uncited lowercase never opening a rule fails" {
  printf -- '\nnever push to main directly.\n' >> "$WS/CLAUDE.md"
  gate
  [ "$status" -eq 1 ]
}

@test "never in the middle of a sentence is ordinary English" {
  printf -- '\nThe build should never take long, and it does not.\n' >> "$WS/CLAUDE.md"
  gate
  [ "$status" -eq 0 ]
}

@test "a cited deny missing from every settings file fails" {
  printf -- '- **Never import** (deny: Bash(terraform import*)).\n' >> "$WS/CLAUDE.md"
  gate
  [ "$status" -eq 1 ]
  [[ "$output" == *"not in any loaded settings file: Bash(terraform import*)"* ]]
}

@test "a deny found only in user settings passes with a warning" {
  mkdir -p "$HOME/.claude"
  printf '{"permissions":{"deny":["Bash(terraform import*)"]}}' > "$HOME/.claude/settings.json"
  printf -- '- **Never import into terraform** (deny: Bash(terraform import*)).\n' >> "$WS/CLAUDE.md"
  gate
  [ "$status" -eq 0 ]
  [[ "$output" == *"exists only in user settings"* ]]
}

@test "extraSettings is read for deny rules" {
  printf '{"permissions":{"deny":["Bash(terraform import*)"]}}' > "$WS/provider.json"
  printf '{"claudeMdGate":{"extraSettings":["provider.json"]}}' > "$WS/.claude/toolkit.config.json"
  printf -- '- **Never import into terraform** (deny: Bash(terraform import*)).\n' >> "$WS/CLAUDE.md"
  gate
  [ "$status" -eq 0 ]
}

@test "a citation whose words are not in the rule passes with a warning" {
  printf -- '- **Never bulk-stage** (deny: Bash(git add -A*)).\n' >> "$WS/CLAUDE.md"
  gate
  [ "$status" -eq 0 ]
  [[ "$output" == *"may not cover the rule"* ]]
}

@test "default volatile patterns: a 40-hex SHA, a private address, a resource id" {
  local v
  for v in '0123456789abcdef0123456789abcdef01234567' '10.20.30.0/24' 'subnet-0a1b2c3d4e5f60718'; do
    cp "$WS/CLAUDE.md" "$WS/orig"
    printf 'See %s.\n' "$v" >> "$WS/CLAUDE.md"
    gate
    mv "$WS/orig" "$WS/CLAUDE.md"
    [ "$status" -eq 1 ] || { echo "not caught: $v" >&2; return 1; }
  done
}

@test "maxBytes, staleStrings and requiredLines come from the config" {
  printf '{"claudeMdGate":{"maxBytes":50}}' > "$WS/.claude/toolkit.config.json"
  gate; [ "$status" -eq 1 ]; [[ "$output" == *"over the 50-byte gate"* ]]
  printf '{"claudeMdGate":{"staleStrings":["guide.md"]}}' > "$WS/.claude/toolkit.config.json"
  gate; [ "$status" -eq 1 ]; [[ "$output" == *"stale string present"* ]]
  printf '{"claudeMdGate":{"requiredLines":["## Verify your change"]}}' > "$WS/.claude/toolkit.config.json"
  gate; [ "$status" -eq 1 ]; [[ "$output" == *"required line missing"* ]]
}

@test "a referenced path that does not exist fails" {
  printf 'Also read `docs/missing.md`.\n' >> "$WS/CLAUDE.md"
  gate
  [ "$status" -eq 1 ]
  [[ "$output" == *"referenced path does not exist: docs/missing.md"* ]]
}

@test "a duplicated or reversed sentinel pair fails" {
  printf '<!-- BEGIN CLAUDE-TOOLKIT -->\nx\n<!-- END CLAUDE-TOOLKIT -->\n<!-- BEGIN CLAUDE-TOOLKIT -->\n' >> "$WS/CLAUDE.md"
  gate; [ "$status" -eq 1 ]
  sed -i '/CLAUDE-TOOLKIT/d' "$WS/CLAUDE.md"
  printf '<!-- END CLAUDE-TOOLKIT -->\nx\n<!-- BEGIN CLAUDE-TOOLKIT -->\n' >> "$WS/CLAUDE.md"
  gate; [ "$status" -eq 1 ]; [[ "$output" == *"END precedes BEGIN"* ]]
}

@test "text inside an installer block is not judged for Never rails or paths" {
  printf '<!-- BEGIN CLAUDE-TOOLKIT -->\n- Never use `./script.sh` here.\n<!-- END CLAUDE-TOOLKIT -->\n' >> "$WS/CLAUDE.md"
  gate
  [ "$status" -eq 0 ]
}

@test "hook: a failing CLAUDE.md edit exits 2 so the model sees it" {
  printf -- '- **Never rebase**.\n' >> "$WS/CLAUDE.md"
  hook "$WS/CLAUDE.md"
  [ "$status" -eq 2 ]
  [[ "$output" == *"cites no deny"* ]]
}

@test "hook: a passing CLAUDE.md edit is silent" {
  hook "CLAUDE.md"
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "hook: editing any other file runs nothing" {
  printf -- '- **Never rebase**.\n' >> "$WS/CLAUDE.md"
  hook "$WS/docs/guide.md"
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "hook: a sibling repo's CLAUDE.md is not judged unless listed in claudeMdGate.files" {
  mkdir -p "$WS/repo-a"
  printf -- '- **Never rebase**.\n' > "$WS/repo-a/CLAUDE.md"
  hook "$WS/repo-a/CLAUDE.md"
  [ "$status" -eq 0 ]
  printf '{"claudeMdGate":{"files":["repo-a/CLAUDE.md"]}}' > "$WS/.claude/toolkit.config.json"
  hook "repo-a/CLAUDE.md"
  [ "$status" -eq 2 ]
}

@test "hook: a 200 KB payload is handled" {
  local big
  big="$(head -c 200000 /dev/zero | tr '\0' 'x')"
  run env CLAUDE_PROJECT_DIR="$WS" bash "$GATE" --hook \
    <<< "$(jq -nc --arg f "$WS/CLAUDE.md" --arg c "$big" '{tool_name:"Write", tool_input:{file_path:$f, content:$c}, cwd:"/"}')"
  [ "$status" -eq 0 ]
}

@test "the workspace template passes the gate against the installer's core and iac denies" {
  bash "$REPO/scripts/defensive-protocol/install.sh" --deny core,iac "$WS" >/dev/null
  rm -f "$WS/CLAUDE.md"
  cp "$REPO/docs/templates/CLAUDE.workspace.md" "$WS/CLAUDE.md"
  mkdir -p "$WS/.claude/rules"; printf '# preflight\n' > "$WS/.claude/rules/environment-preflight.local.md"
  run bash "$GATE" "$WS/CLAUDE.md"
  [ "$status" -eq 0 ]
}

@test "a fresh install of both installers passes the gate" {
  local T; T="$(mktemp -d)"
  bash "$REPO/scripts/claude-toolkit/install.sh" "$T" >/dev/null
  bash "$REPO/scripts/defensive-protocol/install.sh" "$T" >/dev/null
  run bash "$GATE" "$T/CLAUDE.md"
  rm -rf "$T"
  [ "$status" -eq 0 ]
}

@test "the toolkit installer registers the gate hook only with --with claude-md-gate" {
  local T; T="$(mktemp -d)"
  bash "$REPO/scripts/claude-toolkit/install.sh" "$T" >/dev/null
  [ -f "$T/.claude/scripts/verify-claude-md.sh" ]
  ! grep -q 'claude-md-gate' "$T/.claude/settings.json"
  bash "$REPO/scripts/claude-toolkit/install.sh" --with claude-md-gate "$T" >/dev/null
  run jq -e '[.hooks.PostToolUse[].hooks[].command | select(contains("verify-claude-md.sh\" --hook"))] | length == 1' "$T/.claude/settings.json"
  rm -rf "$T"
  [ "$status" -eq 0 ]
}

@test "an uncited Never is not excused by a cited Never later in the same paragraph" {
  printf '\nNever delete production. Never force-push (deny: Bash(git push --force*)).\n' >> "$WS/CLAUDE.md"
  gate
  [ "$status" -eq 1 ]
  [[ "$output" == *"cites no deny: Never delete production."* ]]
}

@test "hook: a configured extra file with another name is gated" {
  printf -- '- **Never rebase**.\n' > "$WS/AGENTS.md"
  printf '{"claudeMdGate":{"files":["AGENTS.md"]}}' > "$WS/.claude/toolkit.config.json"
  hook "$WS/AGENTS.md"
  [ "$status" -eq 2 ]
}
