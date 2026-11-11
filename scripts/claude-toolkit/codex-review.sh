#!/usr/bin/env bash
# codex-review.sh — blocking Codex review with timeout, safe stdin, read-only sandbox,
# and a machine-readable VERDICT line.
#
# Replaces the manually retyped pattern:
#   "Task a codex agent to review... codex exec [PROMPT] via stdin, no backticks"
# and fixes the recurring failure modes: hangs (stdin left open), no timeout,
# writable sandbox, verdicts inferred from tail-streamed output.
#
# Usage:
#   codex-review.sh [-C DIR] [-t SECONDS] [-p "extra instructions"] [--code|--docs]
#                   [--context-file PATH]... [--full-out PATH] MODE
#   -C DIR              run from DIR (a git repo for the modes below; file paths are
#                       then relative to DIR). Use it from a workspace root that is not
#                       itself a git repo to review a sibling repo.
#   -t SECONDS          timeout (default $CODEX_REVIEW_TIMEOUT or 900). Longer than the
#                       Bash foreground limit: run this script in the background.
#   --context-file PATH attach pre-computed tool output (for example terraform validate)
#                       as review evidence. Repeatable. The Codex sandbox cannot load
#                       Terraform providers, so run such checks first and attach them.
#   --full-out PATH     write the full reply to PATH instead of a new temp file
#   MODE:
#     --diff            review unstaged+staged changes vs HEAD (default); untracked
#                       files are NOT sent unless --include-untracked is given. To review
#                       specific new files without sending every untracked file, mark
#                       them intent-to-add first: git add -N <file>...
#                       The number withheld is printed on stdout (UNTRACKED-WITHHELD).
#     --staged          review staged changes only
#     --commits A..B    review a commit range (git log -p); one commit: --commits SHA^!
#     FILE [FILE...]    review specific files
#   KIND (optional; auto-detected from the reviewed paths when omitted):
#     --code            code rubric: P1/P2/P3, correctness and security
#     --docs            document rubric: D1/D2/D3, false claims and bad citations
#
# Output: level-1/2 findings, "SUMMARY: P1=n P2=n P3=n full=<file>" (D for docs), then a
# final "VERDICT: PASS|FAIL" line. The full reply is kept in the full= file (mode 0600);
# the caller owns that file and deletes it when done. If the
# verdict is missing, or FAIL with no level-1/2 lines, the full reply is printed instead.
# A PASS verdict with any level-1/2 finding is reported as FAIL (exit 1).
# Exit codes: 0 = PASS, 1 = FAIL (or missing verdict), 2 = codex error/timeout.
# The selected kind is echoed to stderr: a silently misclassified review changes
# what the verdict means, and stderr is the only place the caller sees it.
set -uo pipefail

TIMEOUT_SECS="${CODEX_REVIEW_TIMEOUT:-900}"
EXTRA=""
MODE="diff"
KIND="auto"
RANGE=""
FILES=()
PATHS=""
C_DIR=""
INCLUDE_UNTRACKED=0
WITHHELD=0
CONTEXT_FILES=()
FULL_OUT=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    -C|-t|-p|--commits|--context-file|--full-out)
      [[ $# -ge 2 ]] || { echo "codex-review: $1 needs a value" >&2; exit 2; } ;;
  esac
  case "$1" in
    -C) C_DIR="$2"; shift 2 ;;
    --include-untracked) INCLUDE_UNTRACKED=1; shift ;;
    --context-file) CONTEXT_FILES+=("$2"); shift 2 ;;
    --full-out) FULL_OUT="$2"; shift 2 ;;
    -t) TIMEOUT_SECS="$2"; shift 2 ;;
    -p) EXTRA="$2"; shift 2 ;;
    --diff) MODE="diff"; shift ;;
    --staged) MODE="staged"; shift ;;
    --commits) MODE="commits"; RANGE="$2"; shift 2 ;;
    --code) KIND="code"; shift ;;
    --docs) KIND="docs"; shift ;;
    -h|--help) grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) MODE="files"; FILES+=("$1"); shift ;;
  esac
done

if [[ -n "$C_DIR" ]]; then
  cd "$C_DIR" || { echo "codex-review: cannot cd to $C_DIR" >&2; exit 2; }
fi

CODEX_CMD=(codex)
# Test-only: CODEX_REVIEW_FAKE runs a stand-in codex script via bash.
[[ -n "${CODEX_REVIEW_FAKE:-}" ]] && CODEX_CMD=(bash "$CODEX_REVIEW_FAKE")

for DEP in git jq "${CODEX_CMD[0]}"; do
  command -v "$DEP" >/dev/null 2>&1 || { echo "codex-review: missing dependency: $DEP" >&2; exit 2; }
done

if [[ "$MODE" != "files" ]] && ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "codex-review: not a git work tree — pass -C <repo>" >&2
  exit 2
fi

# macOS: coreutils installs gtimeout; gnubin may also provide timeout.
TIMEOUT_BIN="$(command -v timeout || command -v gtimeout || true)"
if [[ -z "$TIMEOUT_BIN" ]]; then
  echo "codex-review: need GNU timeout (brew install coreutils)" >&2
  exit 2
fi

# shellcheck disable=SC2015  # either step failing means no temp dir: both take the || branch
WORK="$(mktemp -d "${TMPDIR:-/tmp}/codex-review.XXXXXX")" && [[ -d "$WORK" ]] \
  || { echo "codex-review: cannot create temp directory" >&2; exit 2; }
trap 'rm -rf "$WORK"' EXIT
CTX="$WORK/context.txt"

case "$MODE" in
  diff)
    git diff --no-ext-diff --no-color HEAD > "$CTX" \
      || { echo "codex-review: git diff HEAD failed (no commits yet? use --staged or explicit files)" >&2; exit 2; }
    # Untracked files are sent to an external service, so they are opt-in.
    # NUL-delimited: names with tabs, newlines or non-ASCII characters are neither dropped
    # nor git-quoted.
    while IFS= read -r -d '' f; do
      # Never follow an untracked symlink: its target may be outside the repository.
      if [[ -L "$f" ]]; then
        if (( INCLUDE_UNTRACKED )); then
          printf '\n===== NEW (untracked symlink, target not read): %s -> %s =====\n' "$f" "$(readlink "$f")" >> "$CTX"
        else
          echo "codex-review: untracked, not sent: $f" >&2
          WITHHELD=$((WITHHELD+1))
        fi
        continue
      fi
      [[ -f "$f" ]] || continue
      grep -Iq . "$f" 2>/dev/null || continue   # skip binaries
      if (( INCLUDE_UNTRACKED )); then
        printf '\n===== NEW (untracked): %s =====\n' "$f" >> "$CTX"
        cat "$f" >> "$CTX"
      else
        echo "codex-review: untracked, not sent: $f" >&2
        WITHHELD=$((WITHHELD+1))
      fi
    done < <(git ls-files -z --others --exclude-standard)
    ;;
  staged)  git diff --no-ext-diff --no-color --staged > "$CTX" \
             || { echo "codex-review: git diff --staged failed" >&2; exit 2; } ;;
  commits) git log --patch --no-color "$RANGE" > "$CTX" \
             || { echo "codex-review: git log $RANGE failed" >&2; exit 2; } ;;
  files)
    : > "$CTX"
    for f in "${FILES[@]}"; do
      # Fail fast: a silently-omitted file yields a review of incomplete context,
      # which can return VERDICT: PASS on code that was never actually read.
      if [[ ! -f "$f" ]]; then
        echo "codex-review: no such file: $f" >&2
        exit 2
      fi
      if [[ ! -r "$f" ]]; then
        echo "codex-review: file is not readable: $f" >&2
        exit 2
      fi
      if ! grep -Iq . "$f" 2>/dev/null; then
        echo "codex-review: refusing to review binary file: $f" >&2
        exit 2
      fi
      printf '\n===== %s =====\n' "$f" >> "$CTX"
      cat "$f" >> "$CTX"
    done
    ;;
esac

if [[ ! -s "$CTX" ]]; then
  if (( WITHHELD > 0 )); then
    printf 'UNTRACKED-WITHHELD: %d untracked text file(s) not reviewed (git add -N them, or --include-untracked)\n' "$WITHHELD"
    echo "codex-review: only untracked changes — git add -N the files to review, or pass --include-untracked" >&2
  fi
  echo "codex-review: empty context — nothing to review" >&2
  exit 2
fi

# ${arr[@]+...} form: bash < 4.4 treats an empty array as unbound under set -u.
for f in ${CONTEXT_FILES[@]+"${CONTEXT_FILES[@]}"}; do
  if [[ ! -f "$f" || ! -r "$f" ]]; then
    echo "codex-review: --context-file not readable: $f" >&2
    exit 2
  fi
  printf '\n===== PRE-COMPUTED EVIDENCE (tool output, not under review): %s =====\n' "$f" >> "$CTX"
  cat "$f" >> "$CTX"
done

# ── Review kind ─────────────────────────────────────────────────────────────
# Auto-detect from the paths under review: prose-only -> docs, anything else ->
# code. Mixed sets get the stricter code rubric deliberately — a code defect
# reviewed under the docs rubric is a missed finding, whereas prose under the
# code rubric only produces awkward severity labels. --code/--docs override,
# because a heuristic that silently picks the wrong rubric produces a verdict
# that means something other than what the caller thinks it means.
if [[ "$KIND" == "auto" ]]; then
  case "$MODE" in
    files)   PATHS="$(printf '%s\n' "${FILES[@]}")" ;;
    staged)  PATHS="$(git diff --staged --name-only)" ;;
    diff)    PATHS="$(git diff --name-only HEAD; (( INCLUDE_UNTRACKED )) && git ls-files --others --exclude-standard)" ;;
    commits) PATHS="$(git log --name-only --pretty=format: "$RANGE" | sort -u)" ;;
  esac
  # Tested by emptiness of the -v output, not by `grep -qv`'s exit status: some grep
  # replacements invert -qv's exit status, and a misclassified rubric yields a
  # verdict that means the wrong thing.
  # shellcheck disable=SC2143  # deliberate: see the comment above
  if [[ -n "${PATHS//[[:space:]]/}" ]] \
     && [[ -z "$(grep -vE '\.(md|markdown|txt|rst|adoc)$|^[[:space:]]*$' <<< "$PATHS")" ]]; then
    KIND="docs"
  else
    KIND="code"
  fi
fi
echo "codex-review: kind=$KIND mode=$MODE" >&2

CTX_BYTES="$(wc -c < "$CTX")"
if (( CTX_BYTES > 400000 )); then
  echo "codex-review: warning — context is $((CTX_BYTES / 1024))KB; consider narrowing scope" >&2
fi

if [[ "$KIND" == "docs" ]]; then
read -r -d '' PROMPT <<'EOF' || true
You are a rigorous technical-document reviewer. Review the context below.
Verify claims against the repository: when the document cites a file, path, line number,
or command, read it and confirm it says what the document claims. A citation you cannot
confirm is a D1 finding.
Report only verified findings, one line each, format:
  D1|D2|D3 file:line — problem — fix
D1 = a false claim, an unresolvable citation, or an instruction that breaks something if
followed. D2 = unsupported recommendation, internal contradiction, missing constraint.
D3 = wording, ordering, redundancy.
No praise, no summarising the document back. If a finding is speculative, mark it (unverified).
The FINAL line of your reply must be exactly "VERDICT: PASS" (zero D1/D2 findings)
or "VERDICT: FAIL" (one or more D1/D2 findings).
EOF
else
read -r -d '' PROMPT <<'EOF' || true
You are a rigorous code reviewer. Review the context below (a diff, commit range, or files).
Report only verified findings, one line each, format:
  P1|P2|P3 file:line — problem — fix
P1 = breaks correctness/security, P2 = significant defect, P3 = minor.
No praise, no restating the diff. If a finding is speculative, mark it (unverified).
The FINAL line of your reply must be exactly "VERDICT: PASS" (zero P1/P2 findings)
or "VERDICT: FAIL" (one or more P1/P2 findings).
EOF
fi

EVENTS="$WORK/events.jsonl"
ERRLOG="$WORK/stderr.log"

# Prompt + context piped on stdin ("-"); stdin is consumed and closed — no hang.
# -s read-only: review must never run with a writable sandbox.
{ printf '%s\n\n%s\n\n--- CONTEXT ---\n' "$PROMPT" "$EXTRA"; cat "$CTX"; } | \
  "$TIMEOUT_BIN" --kill-after=10 "$TIMEOUT_SECS" \
  "${CODEX_CMD[@]}" exec --json -s read-only --skip-git-repo-check - \
  > "$EVENTS" 2> "$ERRLOG"
RC=$?

if [[ $RC -eq 124 || $RC -eq 137 ]]; then
  echo "codex-review: TIMEOUT after ${TIMEOUT_SECS}s (process killed)" >&2
  tail -n 5 "$ERRLOG" >&2 || true
  exit 2
elif [[ $RC -ne 0 ]]; then
  echo "codex-review: codex exec failed rc=$RC" >&2
  tail -n 20 "$ERRLOG" >&2 || true
  exit 2
fi

# Same event schema the triad-refine run-codex.sh parses (.item.text of agent messages).
TEXT="$(jq -rs '[.[] | select(.item.type? == "agent_message") | .item.text] | last // empty' "$EVENTS")"
if [[ -z "$TEXT" ]]; then
  echo "codex-review: no agent message found in codex output" >&2
  tail -n 5 "$ERRLOG" >&2 || true
  exit 2
fi

if [[ -n "$FULL_OUT" ]]; then
  FULL="$FULL_OUT"
  # Restrict permissions before any content lands, including when PATH already exists.
  ( umask 077; : >> "$FULL" && chmod 600 "$FULL" && printf '%s\n' "$TEXT" > "$FULL" ) \
    || { echo "codex-review: cannot write $FULL" >&2; exit 2; }
else
  # mktemp creates mode 0600. On failure the verdict still stands: fall back to printing the
  # full reply (no SUMMARY line), which callers already handle.
  # shellcheck disable=SC2015  # mktemp or the write failing both mean: print the reply instead
  FULL="$(mktemp "${TMPDIR:-/tmp}/codex-review-full.XXXXXX" 2>/dev/null)" \
    && printf '%s\n' "$TEXT" > "$FULL" \
    || { echo "codex-review: could not save the full reply; printing it instead" >&2; FULL=""; }
fi

LV="P"; [[ "$KIND" == "docs" ]] && LV="D"
FIND_PRE="^[[:space:]]*([-*][[:space:]]*)?${LV}"
FIND_POST='([[:space:]|]|$)'
count() { grep -cE "${FIND_PRE}$1${FIND_POST}" <<< "$TEXT"; }
SERIOUS="$(grep -E "${FIND_PRE}[12]${FIND_POST}" <<< "$TEXT")"

# Only the final nonempty line counts: a "VERDICT: PASS" quoted earlier in the reply must not
# override the real verdict.
LAST="$(printf '%s\n' "$TEXT" | awk 'NF { l = $0 } END { print l }' | sed 's/[[:space:]]*$//')"
VERDICT=""
if [[ "$LAST" == "VERDICT: PASS" ]]; then
  VERDICT="PASS"; RC=0
elif [[ "$LAST" == "VERDICT: FAIL" ]]; then
  VERDICT="FAIL"; RC=1
else
  echo "codex-review: missing VERDICT line — treating as FAIL" >&2
  RC=1
fi

if [[ "$VERDICT" == "PASS" && -n "$SERIOUS" ]]; then
  echo "codex-review: PASS reported with ${LV}1/${LV}2 findings — treating as FAIL" >&2
  VERDICT="FAIL"; RC=1
fi

if (( WITHHELD > 0 )); then
  printf 'UNTRACKED-WITHHELD: %d untracked text file(s) not reviewed (git add -N them, or --include-untracked)\n' "$WITHHELD"
fi
if [[ -z "$VERDICT" || -z "$FULL" || ( "$VERDICT" == "FAIL" && -z "$SERIOUS" ) ]]; then
  printf '%s\n' "$TEXT"
  # A downgraded PASS must still end on the verdict the exit code reports.
  [[ "$VERDICT" == "FAIL" && "$LAST" != "VERDICT: FAIL" ]] && printf 'VERDICT: FAIL\n'
else
  [[ -n "$SERIOUS" ]] && printf '%s\n' "$SERIOUS"
  printf 'SUMMARY: %s1=%s %s2=%s %s3=%s full=%s\n' \
    "$LV" "$(count 1)" "$LV" "$(count 2)" "$LV" "$(count 3)" "$FULL"
  printf 'VERDICT: %s\n' "$VERDICT"
fi
exit "$RC"
