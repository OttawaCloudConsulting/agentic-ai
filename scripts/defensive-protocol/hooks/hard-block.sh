#!/usr/bin/env bash
# PreToolUse hook: hard block (exit 2) for commands and edits that must never run locally.
# Register for matcher "Bash" AND for "Edit|Write|NotebookEdit".
#
# Blocks, by default: local terraform/terragrunt/tofu apply, destroy, import, taint,
# untaint, refresh, force-unlock and mutating state/workspace verbs; git force-push in
# any argument order; codex review --uncommitted. With .claude/toolkit.config.json ->
# hardBlock it also blocks named deploy wrapper scripts and any mutation of protected
# paths (deny by default: only read-only commands may touch them).
#
# Why a hook as well as permissions.deny: deny rules are prefix matches, so they miss
# `git push origin main --force`, `git -C x push -f`, `bash -c '...'` and `a; b` forms.
# This hook parses the whole command (scripts/defensive-protocol/hooks/lib/cmdparse.py).
#
# WHAT THIS IS NOT: a sandbox. Literal shell syntax is in scope; a command whose binary
# is not a literal token ($TF apply, aliases, python -c, base64 | sh, a script written
# then run) is a documented gap. See docs/templates/control-matrix.md.
#
# FAIL CLOSED: missing python3, a missing or crashing parser, unparseable or empty input, or a
# malformed toolkit.config.json all block (exit 2). With a malformed config, an Edit or
# Write of .claude/toolkit.config.json itself is still allowed so it can be repaired.
# Exit codes: 2 = block (reason on stderr), 0 = allow.

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PARSER="$HERE/lib/cmdparse.py"

if ! command -v python3 >/dev/null 2>&1; then
  printf 'BLOCKED by hard-block: python3 unavailable — cannot inspect the call, failing closed\n' >&2
  exit 2
fi
if [[ ! -f "$PARSER" ]]; then
  printf 'BLOCKED by hard-block: %s missing — reinstall the defensive protocol, failing closed\n' "$PARSER" >&2
  exit 2
fi
python3 -I "$PARSER" hard-block
rc=$?
# 0 = allow, 2 = block (reason already on stderr). Anything else is a crash or an
# unsupported python: fail closed rather than let a non-blocking exit code through.
case "$rc" in
  0|2) exit "$rc" ;;
esac
printf 'BLOCKED by hard-block: the parser exited %s — failing closed\n' "$rc" >&2
exit 2
