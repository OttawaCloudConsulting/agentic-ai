#!/usr/bin/env bats
# tests/hooks.bats — Feature 3.1/3.2 mechanical hook tests
# Run: bats tests/hooks.bats  (from project root)
# Requires: bats-core, jq

HOOKS_DIR="$BATS_TEST_DIRNAME/../scripts/defensive-protocol/hooks"
CHMOD_BLOCK="$HOOKS_DIR/chmod-block.sh"
HIGH_RISK="$HOOKS_DIR/high-risk-gate.sh"
PRE_WRITE="$HOOKS_DIR/pre-write.sh"

# ── chmod-block.sh ────────────────────────────────────────────────────────────

@test "chmod +x is hard-blocked (exit 2)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod +x foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod u+x is hard-blocked (exit 2)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod u+x foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod a+x is hard-blocked (exit 2)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod a+x foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod g+x is hard-blocked (exit 2)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod g+x foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod +rx is hard-blocked (exit 2)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod +rx foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod 755 is hard-blocked (numeric exec bits)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod 755 foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod 777 is hard-blocked (numeric exec bits)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod 777 foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod 700 is hard-blocked (numeric exec bits)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod 700 foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod 711 is hard-blocked (numeric exec bits)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod 711 foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod 644 is allowed (no exec bit)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod 644 foo.sh"}}'
  [ "$status" -eq 0 ]
}

@test "chmod 600 is allowed (no exec bit)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod 600 foo.sh"}}'
  [ "$status" -eq 0 ]
}

@test "chmod 444 is allowed (no exec bit)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod 444 foo.sh"}}'
  [ "$status" -eq 0 ]
}

@test "chmod a-x is allowed (removing exec bit)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod a-x foo.sh"}}'
  [ "$status" -eq 0 ]
}

@test "chmod -R 644 is allowed (recursive, no exec)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod -R 644 dir/"}}'
  [ "$status" -eq 0 ]
}

@test "non-chmod Bash command is allowed by chmod-block" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"ls -la"}}'
  [ "$status" -eq 0 ]
}

@test "empty command is allowed by chmod-block" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":""}}'
  [ "$status" -eq 0 ]
}

@test "chmod u=rwx is hard-blocked (symbolic assignment with exec)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod u=rwx foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod a=rx is hard-blocked (symbolic assignment with exec)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod a=rx foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod ug=rx is hard-blocked (symbolic assignment with exec)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod ug=rx foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod o=x is hard-blocked (symbolic assignment with exec)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod o=x foo.sh"}}'
  [ "$status" -eq 2 ]
}

@test "chmod u=rw is allowed (symbolic assignment, no exec bit)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod u=rw foo.sh"}}'
  [ "$status" -eq 0 ]
}

@test "chmod a=r is allowed (symbolic assignment, no exec bit)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"chmod a=r foo.sh"}}'
  [ "$status" -eq 0 ]
}

# KNOWN MISS (documented coverage boundary): obfuscated chmod via variable indirection
# The hook matches the literal command string; env-indirected commands cannot be caught.
@test "obfuscated chmod via \$VAR is not caught (documented miss)" {
  run bash "$CHMOD_BLOCK" <<< '{"tool_name":"Bash","tool_input":{"command":"CMD=chmod; $CMD +x foo.sh"}}'
  [ "$status" -eq 0 ]
}

# ── high-risk-gate.sh ─────────────────────────────────────────────────────────

_assert_ask() {
  [[ "$output" == *'"permissionDecision":"ask"'* ]]
}

@test "rm -rf triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"rm -rf /tmp/test"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "rm -fr triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"rm -fr /tmp/test"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "rm -r -f triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"rm -r -f /tmp/test"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "rm -f -r triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"rm -f -r /tmp/test"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git push --force triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git push --force"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git push -f triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git push -f origin main"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git push +refspec triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git push origin +main:main"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git push --delete triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git push --delete origin branch"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git reset --hard triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git reset --hard HEAD~1"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git rebase triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git rebase main"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git rebase -i triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git rebase -i HEAD~3"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git branch -D triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git branch -D old-branch"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git commit --amend triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git commit --amend"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git commit --amend --no-edit triggers ask" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git commit --amend --no-edit"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git commit --no-edit --amend triggers ask (--amend not first arg)" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git commit --no-edit --amend"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git commit -m msg --amend triggers ask (--amend after -m)" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git commit -m \"fix typo\" --amend"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git commit -m msg without --amend is not gated" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git commit -m \"add feature\""}}'
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "DROP TABLE triggers ask (uppercase)" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"psql -c \"DROP TABLE users;\""}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "drop table triggers ask (lowercase)" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"psql -c \"drop table users;\""}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "migrate triggers ask (rake db:migrate)" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"rake db:migrate"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "migrate triggers ask (standalone)" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"migrate"}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "ls is not gated" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"ls -la"}}'
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "git status is not gated" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git status"}}'
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "git push without force is not gated" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git push origin main"}}'
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "git branch -d (soft delete) is not gated" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"git branch -d old-branch"}}'
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "empty command is not gated" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":""}}'
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

# KNOWN MISS (documented): rm without recursive flag — non-recursive deletion not gated
@test "rm without recursive flag is not gated (documented miss)" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"rm file.txt"}}'
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

# KNOWN MISS (documented): obfuscated destructive command via env-indirection
@test "rm through a variable is not caught (documented miss)" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":"DEL=\"rm -rf\"; $DEL /tmp/test"}}'
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

# ── pre-write.sh (native-tool reminder) ───────────────────────────────────────

@test "Write tool triggers overwrite reminder" {
  run bash "$PRE_WRITE" <<< '{"tool_name":"Write","tool_input":{"file_path":"foo.txt","content":"bar"}}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"additionalContext"'* ]]
}

@test "Edit tool triggers overwrite reminder" {
  run bash "$PRE_WRITE" <<< '{"tool_name":"Edit","tool_input":{"file_path":"foo.txt"}}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"additionalContext"'* ]]
}

# ── failure-reminder.sh (Feature 3.2 production PostToolUseFailure hook) ──────

FAILURE_REMINDER="$HOOKS_DIR/failure-reminder.sh"

@test "F3.2: failing Bash payload emits additionalContext" {
  run bash "$FAILURE_REMINDER" <<< '{"tool_name":"Bash","tool_input":{"command":"cat /nonexistent"},"error":"cat: /nonexistent: No such file or directory"}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"additionalContext"'* ]]
}

@test "F3.2: hookEventName is PostToolUseFailure" {
  run bash "$FAILURE_REMINDER" <<< '{"tool_name":"Bash","tool_input":{"command":"false"},"error":"exit 1"}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"hookEventName":"PostToolUseFailure"'* ]]
}

@test "F3.2: short error emits STOP one-liner" {
  run bash "$FAILURE_REMINDER" <<< '{"tool_name":"Bash","tool_input":{"command":"false"},"error":"exit 1"}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'STOP'* ]]
}

@test "F3.2: substantive error (>=80 chars) emits full FAILED/THEORY/PROPOSE template" {
  run bash "$FAILURE_REMINDER" <<< '{"tool_name":"Bash","tool_input":{"command":"npm install"},"error":"npm ERR! code ERESOLVE\nnpm ERR! ERESOLVE unable to resolve dependency tree\nnpm ERR! Found incompatible module in node_modules."}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'THEORY'* ]]
}

@test "F3.2: success payload (no error field) emits no reminder" {
  run bash "$FAILURE_REMINDER" <<< '{"tool_name":"Bash","tool_input":{"command":"echo hello"},"tool_response":"hello\n"}'
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "F3.2: output is valid JSON" {
  run bash "$FAILURE_REMINDER" <<< '{"tool_name":"Bash","tool_input":{"command":"false"},"error":"exit 1"}'
  [ "$status" -eq 0 ]
  printf '%s' "$output" | jq . > /dev/null
}

# ── high-risk-gate.sh: former bypasses (segment parser) ─────────────────

_hr() {  # _hr COMMAND — run the gate on a Bash payload built by jq
  run bash "$HIGH_RISK" <<< "$(jq -nc --arg c "$1" '{tool_name:"Bash",tool_input:{command:$c}}')"
}

@test "rm -rf after a semicolon triggers ask" {
  _hr 'echo a; rm -rf /tmp/x'; [ "$status" -eq 0 ]; _assert_ask
}

@test "force-push after && triggers ask" {
  _hr 'make && git push --force'; [ "$status" -eq 0 ]; _assert_ask
}

@test "git -C push -f triggers ask" {
  _hr 'git -C repo push -f origin main'; [ "$status" -eq 0 ]; _assert_ask
}

@test "git -C reset --hard triggers ask" {
  _hr 'git -C repo reset --hard HEAD~1'; [ "$status" -eq 0 ]; _assert_ask
}

@test "git -c k=v rebase triggers ask" {
  _hr 'git -c core.editor=true rebase main'; [ "$status" -eq 0 ]; _assert_ask
}

@test "rebase after a newline triggers ask" {
  _hr $'git fetch\ngit rebase origin/main'; [ "$status" -eq 0 ]; _assert_ask
}

@test "--amend inside bash -c triggers ask" {
  _hr "bash -c 'git commit --amend --no-edit'"; [ "$status" -eq 0 ]; _assert_ask
}

@test "codex exec after cd triggers ask" {
  _hr 'cd /tmp && codex exec "summarise"'; [ "$status" -eq 0 ]; _assert_ask
  [[ "$output" == *"codex-review.sh"* ]]
}

@test "git push with a computed branch triggers ask" {
  _hr 'git push -u origin "$BRANCH"'; [ "$status" -eq 0 ]; _assert_ask
}

@test "git push with a literal branch is not gated" {
  _hr 'git push -u origin feature/x'; [ "$status" -eq 0 ]; [ -z "$output" ]
}

@test "git branch -d (soft delete) after && is not gated" {
  _hr 'git fetch && git branch -d feature/x'; [ "$status" -eq 0 ]; [ -z "$output" ]
}

@test "empty input fails closed (ask)" {
  run bash "$HIGH_RISK" < /dev/null
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "unparseable input fails closed (ask)" {
  run bash "$HIGH_RISK" <<< 'not json'
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "missing parser fails closed (ask)" {
  local d
  d="$(mktemp -d)"
  cp "$HIGH_RISK" "$d/high-risk-gate.sh"
  run bash "$d/high-risk-gate.sh" <<< '{"tool_name":"Bash","tool_input":{"command":"ls"}}'
  rm -rf "$d"
  [ "$status" -eq 0 ]
  _assert_ask
}

@test "git branch -df (combined force delete) triggers ask" {
  _hr 'git branch -df old-branch'; [ "$status" -eq 0 ]; _assert_ask
}

@test "git push of an empty-source refspec (delete) triggers ask" {
  _hr 'git push origin :main'; [ "$status" -eq 0 ]; _assert_ask
}

@test "a wrong-typed payload fails closed (ask)" {
  run bash "$HIGH_RISK" <<< '{"tool_name":"Bash","tool_input":{"command":1}}'
  [ "$status" -eq 0 ]
  _assert_ask
}

# ── aws-session-check.sh ────────────────────────────────────────────────

AWS_CHECK="$HOOKS_DIR/aws-session-check.sh"

_aws_fixture() {
  AH="$(mktemp -d)"
  mkdir -p "$AH/.aws/sso/cache"
  cat > "$AH/.aws/config" <<'CFG'
[profile app-ro]
sso_session = corp
[sso-session corp]
sso_start_url = https://example.awsapps.com/start
[profile legacy]
sso_start_url = https://legacy.example.com/start
[profile plain]
region = ca-central-1
CFG
  local corp legacy other
  corp="$(printf '%s' corp | sha1sum | cut -d' ' -f1)"
  legacy="$(printf '%s' https://legacy.example.com/start | sha1sum | cut -d' ' -f1)"
  printf '{"accessToken":"x","expiresAt":"2099-01-01T00:00:00Z"}' > "$AH/.aws/sso/cache/$corp.json"
  printf '{"accessToken":"x","expiresAt":"2000-01-01T00:00:00Z"}' > "$AH/.aws/sso/cache/$legacy.json"
  sleep 1
  # newest file belongs to another session: the hook must not pick it for app-ro
  printf '{"accessToken":"x","expiresAt":"2050-06-06T00:00:00Z"}' > "$AH/.aws/sso/cache/zzzz-other.json"
}

@test "aws-session-check reads the active profile's sso-session cache file" {
  _aws_fixture
  run env HOME="$AH" AWS_PROFILE=app-ro bash "$AWS_CHECK"
  rm -rf "$AH"
  [ "$status" -eq 0 ]
  [[ "$output" == *"profile app-ro: SSO token expiresAt=2099-01-01T00:00:00Z"* ]]
}

@test "aws-session-check reports an expired legacy-profile token" {
  _aws_fixture
  run env HOME="$AH" AWS_PROFILE=legacy bash "$AWS_CHECK"
  rm -rf "$AH"
  [ "$status" -eq 0 ]
  [[ "$output" == *"EXPIRED"* ]]
}

@test "aws-session-check falls back to the newest token and says so" {
  _aws_fixture
  run env HOME="$AH" AWS_PROFILE=plain bash "$AWS_CHECK"
  rm -rf "$AH"
  [ "$status" -eq 0 ]
  [[ "$output" == *"no SSO settings"* ]]
  [[ "$output" == *"2050-06-06"* ]]
}

@test "aws-session-check exits 0 with an empty or missing cache" {
  local h
  h="$(mktemp -d)"
  run env HOME="$h" bash "$AWS_CHECK"
  [ "$status" -eq 0 ]
  mkdir -p "$h/.aws/sso/cache"
  run env HOME="$h" bash "$AWS_CHECK"
  rm -rf "$h"
  [ "$status" -eq 0 ]
  [[ "$output" == *"no SSO access token"* ]]
}

# ── plan-doc-guard.sh ───────────────────────────────────────────────────

PDG="$HOOKS_DIR/plan-doc-guard.sh"

_pdg() {  # _pdg TOOL FILE CWD
  run env CLAUDE_PROJECT_DIR="$3" bash "$PDG" <<< "$(jq -nc --arg t "$1" --arg f "$2" --arg d "$3" '{tool_name:$t, tool_input:{file_path:$f}, cwd:$d}')"
}

@test "plan-doc-guard denies Write to an existing progress.txt" {
  local d; d="$(mktemp -d)"; printf 'x\n' > "$d/progress.txt"
  _pdg Write progress.txt "$d"; rm -rf "$d"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"permissionDecision":"deny"'* ]]
}

@test "plan-doc-guard allows creating a new plan document and any Edit" {
  local d; d="$(mktemp -d)"
  _pdg Write prd.md "$d"
  [ -z "$output" ]
  printf 'x\n' > "$d/prd.md"
  _pdg Edit prd.md "$d"; rm -rf "$d"
  [ -z "$output" ]
}

@test "plan-doc-guard honours planDocGuard.basenames" {
  local d; d="$(mktemp -d)"; mkdir -p "$d/.claude"
  printf '{"planDocGuard":{"basenames":["ROADMAP.md"]}}' > "$d/.claude/toolkit.config.json"
  printf 'x\n' > "$d/ROADMAP.md"; printf 'x\n' > "$d/progress.txt"
  _pdg Write ROADMAP.md "$d"
  [[ "$output" == *'"permissionDecision":"deny"'* ]]
  _pdg Write progress.txt "$d"; rm -rf "$d"
  [ -z "$output" ]
}
