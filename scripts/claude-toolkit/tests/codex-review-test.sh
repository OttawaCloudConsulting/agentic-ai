#!/usr/bin/env bash
# codex-review-test.sh — offline tests for codex-review.sh using the CODEX_REVIEW_FAKE seam.
# Run: bash scripts/claude-toolkit/tests/codex-review-test.sh
# Nothing is sent anywhere: the fake codex records its stdin and replies with a canned verdict.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$HERE/../codex-review.sh"
T="$(mktemp -d "${TMPDIR:-/tmp}/codex-review-test.XXXXXX")" || exit 1
[[ -n "$T" && -d "$T" ]] || exit 1
trap 'rm -rf "$T"' EXIT
# Isolate git from the caller's environment and config.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY \
      GIT_CONFIG_GLOBAL GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS GIT_CONFIG GIT_TEMPLATE_DIR
export HOME="$T" GIT_CONFIG_NOSYSTEM=1
gitq() { git -c core.hooksPath=/dev/null -c commit.gpgsign=false "$@"; }
export TMPDIR="$T"   # keep the script's temp and full-reply files inside the test dir

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf 'ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf 'FAIL %s\n' "$1"; }

# Fake codex: saves the piped prompt+context, emits one agent_message event whose text
# comes from $FAKE_REPLY.
cat > "$T/fake-codex.sh" <<'EOF'
cat > "$FAKE_STDIN_OUT"
jq -cn --arg t "$FAKE_REPLY" '{item:{type:"agent_message",text:$t}}'
EOF
export CODEX_REVIEW_FAKE="$T/fake-codex.sh"
export FAKE_STDIN_OUT="$T/sent.txt"

REPO="$T/repo"
mkdir -p "$REPO"
gitq -C "$REPO" init -q --template=
gitq -C "$REPO" -c user.email=t@example.invalid -c user.name=t commit -q --allow-empty -m init
printf 'tracked\n' > "$REPO/a.sh"
git -C "$REPO" add a.sh
printf 'SECRET-UNTRACKED\n' > "$REPO/scratch.txt"

# 1. --diff does not send untracked files by default.
export FAKE_REPLY=$'nothing\nVERDICT: PASS'
bash "$SCRIPT" -C "$REPO" --diff >/dev/null 2>"$T/err"; rc=$?
if [[ $rc -eq 0 ]] && ! grep -q SECRET-UNTRACKED "$T/sent.txt" && grep -q 'untracked, not sent: scratch.txt' "$T/err"; then
  ok "untracked files withheld by default"; else bad "untracked files withheld by default (rc=$rc)"; fi

# 1b. The withheld count is reported on stdout, where callers read.
out="$(bash "$SCRIPT" -C "$REPO" --diff 2>/dev/null)"
if grep -q '^UNTRACKED-WITHHELD: 1 ' <<< "$out"; then ok "withheld count on stdout"; else bad "withheld count on stdout"; fi

# 1c. git add -N brings a chosen new file into the diff without --include-untracked.
printf 'NEW-FEATURE-FILE\n' > "$REPO/new.sh"
git -C "$REPO" add -N new.sh
bash "$SCRIPT" -C "$REPO" --diff >/dev/null 2>&1
if grep -q NEW-FEATURE-FILE "$T/sent.txt" && ! grep -q SECRET-UNTRACKED "$T/sent.txt"; then
  ok "intent-to-add file reviewed, others withheld"; else bad "intent-to-add file reviewed, others withheld"; fi

# 1d. Only untracked changes: no review (exit 2), and the withheld count still reaches stdout.
REPO2="$T/repo2"; mkdir -p "$REPO2"; gitq -C "$REPO2" init -q --template=
gitq -C "$REPO2" -c user.email=t@example.invalid -c user.name=t commit -q --allow-empty -m init
printf 'x\n' > "$REPO2/only-untracked.txt"
out="$(bash "$SCRIPT" -C "$REPO2" --diff 2>/dev/null)"; rc=$?
if [[ $rc -eq 2 ]] && grep -q '^UNTRACKED-WITHHELD: 1 ' <<< "$out"; then
  ok "only-untracked exits 2 and reports withheld"; else bad "only-untracked exits 2 and reports withheld (rc=$rc)"; fi

# 1e. A non-ASCII untracked name is counted, not dropped.
printf 'y\n' > "$REPO2/café.txt"
out="$(bash "$SCRIPT" -C "$REPO2" --diff 2>/dev/null)"
if grep -q '^UNTRACKED-WITHHELD: 2 ' <<< "$out"; then ok "non-ASCII untracked name counted"; else bad "non-ASCII untracked name counted"; fi

# 1f. An untracked symlink is never dereferenced, even with --include-untracked.
printf 'OUTSIDE-SECRET\n' > "$T/outside.txt"
ln -s "$T/outside.txt" "$REPO/link-out"
export FAKE_REPLY=$'VERDICT: PASS'
bash "$SCRIPT" -C "$REPO" --diff --include-untracked >/dev/null 2>&1
if ! grep -q OUTSIDE-SECRET "$T/sent.txt" && grep -q 'untracked symlink, target not read' "$T/sent.txt"; then
  ok "untracked symlink not followed"; else bad "untracked symlink not followed"; fi
rm -f "$REPO/link-out"

# 1g. A missing option value is a usage error (exit 2), not a FAIL verdict.
bash "$SCRIPT" -C "$REPO" --diff -t >/dev/null 2>&1; rc=$?
if [[ $rc -eq 2 ]]; then ok "missing option value exits 2"; else bad "missing option value exits 2 (rc=$rc)"; fi

# 2. --include-untracked sends them.
bash "$SCRIPT" -C "$REPO" --diff --include-untracked >/dev/null 2>&1
if grep -q SECRET-UNTRACKED "$T/sent.txt"; then ok "--include-untracked sends untracked"; else bad "--include-untracked sends untracked"; fi

# 3. PASS alongside a P1 finding is downgraded to FAIL.
export FAKE_REPLY=$'P1 a.sh:1 — broken — fix\nVERDICT: PASS'
out="$(bash "$SCRIPT" -C "$REPO" --diff 2>/dev/null)"; rc=$?
if [[ $rc -eq 1 ]] && grep -q '^VERDICT: FAIL' <<< "$out"; then ok "PASS with P1 becomes FAIL"; else bad "PASS with P1 becomes FAIL (rc=$rc)"; fi

# 4. Missing verdict is FAIL, not PASS.
export FAKE_REPLY='no verdict here'
bash "$SCRIPT" -C "$REPO" --diff >/dev/null 2>&1; rc=$?
if [[ $rc -eq 1 ]]; then ok "missing verdict is FAIL"; else bad "missing verdict is FAIL (rc=$rc)"; fi

# 4b. A quoted "VERDICT: PASS" earlier in the reply does not beat the final FAIL.
export FAKE_REPLY=$'Example output:\nVERDICT: PASS\nnothing parsed as serious\nVERDICT: FAIL'
bash "$SCRIPT" -C "$REPO" --diff >/dev/null 2>&1; rc=$?
if [[ $rc -eq 1 ]]; then ok "final verdict line wins"; else bad "final verdict line wins (rc=$rc)"; fi

# 5. --context-file is attached as evidence.
printf 'VALIDATE-OUTPUT-MARKER\n' > "$T/validate.txt"
export FAKE_REPLY=$'VERDICT: PASS'
bash "$SCRIPT" -C "$REPO" --diff --context-file "$T/validate.txt" >/dev/null 2>&1
if grep -q VALIDATE-OUTPUT-MARKER "$T/sent.txt" && grep -q 'PRE-COMPUTED EVIDENCE' "$T/sent.txt"; then
  ok "--context-file attached"; else bad "--context-file attached"; fi

# 6. Missing --context-file is a review error (exit 2), never a silent omission.
bash "$SCRIPT" -C "$REPO" --diff --context-file "$T/nope.txt" >/dev/null 2>&1; rc=$?
if [[ $rc -eq 2 ]]; then ok "missing --context-file exits 2"; else bad "missing --context-file exits 2 (rc=$rc)"; fi

# 7. --full-out writes the full reply, mode 0600 even over an existing file, and SUMMARY points at it.
( umask 022; : > "$T/full.txt"; chmod 644 "$T/full.txt" )
export FAKE_REPLY=$'P2 a.sh:1 — x — y\nP3 a.sh:1 — z — w\nVERDICT: FAIL'
out="$(bash "$SCRIPT" -C "$REPO" --diff --full-out "$T/full.txt" 2>/dev/null)"
mode="$(stat -c '%a' "$T/full.txt" 2>/dev/null || stat -f '%Lp' "$T/full.txt")"
if grep -q "full=$T/full.txt" <<< "$out" && grep -q '^P3' "$T/full.txt" && [[ "$mode" == "600" ]]; then
  ok "--full-out written 0600 and referenced"; else bad "--full-out written 0600 and referenced (mode=$mode)"; fi

# 8. Docs rubric auto-detected for markdown-only file reviews.
printf '# doc\n' > "$REPO/README.md"
export FAKE_REPLY=$'VERDICT: PASS'
bash "$SCRIPT" -C "$REPO" README.md >/dev/null 2>"$T/err"
if grep -q 'kind=docs' "$T/err"; then ok "docs rubric auto-detected"; else bad "docs rubric auto-detected"; fi

# 9. A non-git directory needs -C for diff modes.
mkdir -p "$T/plain"
( cd "$T/plain" && bash "$SCRIPT" --diff >/dev/null 2>&1 ); rc=$?
if [[ $rc -eq 2 ]]; then ok "diff outside a git repo exits 2"; else bad "diff outside a git repo exits 2 (rc=$rc)"; fi

printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[[ $FAIL -eq 0 ]]
