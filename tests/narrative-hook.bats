#!/usr/bin/env bats
# tests/narrative-hook.bats — scripts/claude-toolkit/hooks/narrative-on-session-end.sh,
# run against a fake claude binary (NARRATIVE_CLAUDE_BIN) and a fixture transcript.
# Run: bats tests/narrative-hook.bats  (from project root)
# Requires: bats-core, jq

REPO="$(cd "$BATS_TEST_DIRNAME/.." && pwd)"
HOOK="$REPO/scripts/claude-toolkit/hooks/narrative-on-session-end.sh"
GITW="$REPO/scripts/claude-toolkit/hooks/narrative-git.sh"

setup() {
  WS="$(mktemp -d)"; WS="$(cd "$WS" && pwd -P)"
  STATE="$(mktemp -d)"
  FAKE="$WS/fake-claude"
  # write the argument list to a temp file, then rename: the test never reads a partial list
  printf '#!/usr/bin/env bash\nfor a in "$@"; do printf "%%s\\n" "$a"; done > "%s/args.tmp"\nmv "%s/args.tmp" "%s/args.txt"\n' \
    "$WS" "$WS" "$WS" > "$FAKE"
  mkdir -p "$WS/.claude"
}

teardown() { rm -rf "$WS" "$STATE"; }

transcript() {  # transcript N_TOOL_USES
  local t="$WS/t.jsonl" i
  printf '%s\n' '{"type":"user","message":{"content":"please fix the thing"}}' > "$t"
  for ((i = 0; i < $1; i++)); do
    printf '%s\n' '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Read","input":{}}]}}' >> "$t"
  done
  printf '%s' "$t"
}

run_hook() {  # run_hook TRANSCRIPT
  jq -nc --arg t "$1" --arg d "$WS" '{session_id:"sid-1", transcript_path:$t, cwd:$d, reason:"clear"}' \
    | env -u NARRATIVE_HOOK_CHILD XDG_STATE_HOME="$STATE" CLAUDE_PROJECT_DIR="$WS" \
        NARRATIVE_CLAUDE_BIN="bash $FAKE" NARRATIVE_DELAY=0 bash "$HOOK"
}

wait_for_args() {
  local i
  for ((i = 0; i < 50; i++)); do [[ -s "$WS/args.txt" ]] && return 0; sleep 0.1; done
  return 1
}

@test "a substantive session forks claude with the scoped allowlist and returns at once" {
  run run_hook "$(transcript 6)"
  [ "$status" -eq 0 ]
  wait_for_args
  grep -qFx -- '--fork-session' "$WS/args.txt"
  grep -qFx -- 'sid-1' "$WS/args.txt"
  grep -qFx -- 'dontAsk' "$WS/args.txt"
  grep -qFx -- "Write(/$WS/DailyReports/narratives/**)" "$WS/args.txt"
  grep -qFx -- "Edit(/$WS/DailyReports/narratives/**)" "$WS/args.txt"
  ! grep -qFx -- '--model' "$WS/args.txt"
  [ -d "$WS/DailyReports/narratives" ]
  ls "$STATE/claude-narrative-hook/"*-sid-1.log >/dev/null
}

@test "below the tool-use threshold nothing runs" {
  run run_hook "$(transcript 2)"
  [ "$status" -eq 0 ]
  sleep 0.5
  [ ! -e "$WS/args.txt" ]
}

@test "narrativeHook config sets the model and the threshold" {
  printf '{"narrativeHook":{"model":"claude-sonnet-5-5","minToolUses":1}}' > "$WS/.claude/toolkit.config.json"
  run run_hook "$(transcript 1)"
  wait_for_args
  grep -qFx -- 'claude-sonnet-5-5' "$WS/args.txt"
}

@test "a child run (NARRATIVE_HOOK_CHILD) never forks again" {
  run bash -c "jq -nc --arg t '$(transcript 9)' --arg d '$WS' '{session_id:\"s\",transcript_path:\$t,cwd:\$d}' \
    | NARRATIVE_HOOK_CHILD=1 NARRATIVE_CLAUDE_BIN='bash $FAKE' NARRATIVE_DELAY=0 bash '$HOOK'"
  [ "$status" -eq 0 ]
  sleep 0.5
  [ ! -e "$WS/args.txt" ]
}

@test "narrative-git allows only read-only subcommands and options" {
  git -C "$WS" init -q
  run bash "$GITW" "$WS" status
  [ "$status" -eq 0 ]
  run bash "$GITW" "$WS" commit -m x
  [ "$status" -eq 2 ]
  run bash "$GITW" "$WS" log --output=/tmp/x
  [ "$status" -eq 2 ]
  run bash "$GITW" "$WS" diff --ext-diff
  [ "$status" -eq 2 ]
  run bash "$GITW" "$WS" diff --ext-dif
  [ "$status" -eq 2 ]
  run bash "$GITW" "$WS" log -p --textcon
  [ "$status" -eq 2 ]
  run bash "$GITW" "$WS" diff --no-ext-diff --stat
  [ "$status" -eq 0 ]
}
