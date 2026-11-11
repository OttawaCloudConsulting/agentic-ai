#!/usr/bin/env bash
# PreToolUse hook: Bash — high-risk command gate (permissionDecision: ask)
# Feature 3.1. Production script.
# Covered: rm with recursive + force flags, git push --force/-f/+refspec/--delete (and a
#          push with a computed argument), git reset --hard, git rebase, git branch -D,
#          git commit --amend, DROP (case-insensitive), migrate, and a bare codex exec
#          (nudged toward .claude/scripts/codex-review.sh).
# Matching: every segment of the command is judged on every token position, so `a; b`,
#          `x && y`, newlines, `bash -c '...'` and git global options such as -C do not
#          hide a match (scripts/defensive-protocol/hooks/lib/cmdparse.py).
# Fails closed: empty or unparseable input, missing python3, a missing or crashing parser -> ask.
# Coverage boundary: a command whose binary is not a literal token (aliases,
#          env-indirection, base64|sh) is not caught.
# See docs/ARCHITECTURE_AND_DESIGN.md Design Decisions #1, #4.

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PARSER="$HERE/lib/cmdparse.py"

_ask_closed() {
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"HIGH-RISK gate cannot inspect this command (%s). Stop. State DOING/EXPECT/IF-MISMATCH and wait for user confirmation."}}\n' "$1"
  exit 0
}

command -v python3 >/dev/null 2>&1 || _ask_closed "python3 unavailable"
[[ -f "$PARSER" ]] || _ask_closed "parser missing — reinstall the defensive protocol"
out="$(python3 -I "$PARSER" high-risk)"
rc=$?
# A crash or an unsupported python exits non-zero: ask rather than let the command through.
[[ "$rc" -eq 0 ]] || _ask_closed "parser exited $rc"
[[ -n "$out" ]] && printf '%s\n' "$out"
exit 0
