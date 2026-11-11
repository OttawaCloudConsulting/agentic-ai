#!/usr/bin/env bash
# narrative-git.sh — read-only git for the narrative fork (narrative-on-session-end.sh).
# Usage: bash narrative-git.sh <repo-dir> <log|show|status|diff> [args...]
# Only those four subcommands; options that write files or run external programs are
# refused; inherited GIT_* environment is cleared.
set -euo pipefail

usage="usage: narrative-git.sh <repo-dir> <log|show|status|diff> [args...]"
[[ $# -ge 2 ]] || { echo "$usage" >&2; exit 2; }

repo=$1 sub=$2
shift 2

case "$sub" in
  log|show|status|diff) ;;
  *) echo "narrative-git: subcommand not allowed: $sub" >&2; exit 2 ;;
esac

for arg in "$@"; do
  case "$arg" in
    # git accepts unambiguous abbreviations of long options, so match prefixes
    --out*|--ext*|--tex*|--show-sig*|-o*)
      echo "narrative-git: option not allowed: $arg" >&2; exit 2 ;;
  esac
done

unset "${!GIT_@}"

extra=()
[[ "$sub" == status ]] || extra=(--no-ext-diff --no-textconv)

# --no-optional-locks: `status` must not refresh (write) the repository's index
exec git --no-optional-locks -C "$repo" --no-pager -c core.fsmonitor=false -c log.showSignature=false \
  "$sub" "${extra[@]}" "$@"
