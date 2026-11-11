#!/usr/bin/env bash
# SessionEnd hook (optional; install with: bash scripts/claude-toolkit/install.sh --with narrative-hook)
# Forks the ending session in the background and asks it to file a session narrative
# (/narrative) into the narratives directory. Returns immediately; never blocks the exit.
#
# Gate: at least one real user prompt and at least narrativeHook.minToolUses tool calls
# (default 5) in the transcript; otherwise nothing runs.
# The fork runs with --permission-mode dontAsk and a narrow allowlist: Read/Glob/Grep, the
# narrative skill, ls/date, the read-only git wrapper (narrative-git.sh), the checker, and
# Edit/Write scoped to the narratives directory.
#
# Config (.claude/toolkit.config.json -> narrativeHook, all optional):
#   model         model for the fork (default: the user's default model)
#   minToolUses   gate threshold (default 5)
# Narratives are filed in DailyReports/narratives/ (the narrative skill's location).
# Every fork writes its output to ${XDG_STATE_HOME:-~/.local/state}/claude-narrative-hook/,
# one log per session, so a failed filing is visible there.
# Test seams: NARRATIVE_CLAUDE_BIN, a command and its leading arguments (default claude),
# and NARRATIVE_DELAY seconds (default 3).
set -uo pipefail

[[ -n "${NARRATIVE_HOOK_CHILD:-}" ]] && exit 0
command -v jq >/dev/null 2>&1 || exit 0

input="$(cat)"
sid="$(jq -r '.session_id // empty' <<< "$input" 2>/dev/null)"
transcript="$(jq -r '.transcript_path // empty' <<< "$input" 2>/dev/null)"
cwd="$(jq -r '.cwd // empty' <<< "$input" 2>/dev/null)"
reason="$(jq -r '.reason // empty' <<< "$input" 2>/dev/null)"
[[ -n "$sid" && -f "$transcript" && -d "$cwd" ]] || exit 0

root="${CLAUDE_PROJECT_DIR:-$cwd}"
cfg="$root/.claude/toolkit.config.json"
model="" min_tools=5 out_dir="DailyReports/narratives"
if [[ -f "$cfg" ]]; then
  model="$(jq -r '.narrativeHook.model // empty' "$cfg" 2>/dev/null)"
  min_tools="$(jq -r '.narrativeHook.minToolUses // 5' "$cfg" 2>/dev/null)"
fi
[[ "$min_tools" =~ ^[0-9]+$ ]] || min_tools=5

prompts="$(jq -R 'fromjson? | select(.type == "user") | .message.content
  | if type == "string" then select(startswith("<") | not)
    else .[]? | select(.type == "text") end' -c "$transcript" 2>/dev/null | wc -l)"
tools="$(jq -R 'fromjson? | select(.type == "assistant") | .message.content[]? | select(.type == "tool_use")' \
  -c "$transcript" 2>/dev/null | wc -l)"
(( prompts >= 1 && tools >= min_tools )) || exit 0

log_dir="${XDG_STATE_HOME:-$HOME/.local/state}/claude-narrative-hook"
mkdir -p "$log_dir" || exit 0
log="$log_dir/$(date +%Y%m%dT%H%M%S)-${sid}.log"

hook_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
git_wrapper="bash $hook_dir/narrative-git.sh"
checker="python3 $root/.claude/skills/narrative/scripts/check_narrative.py"
narr_abs="${root%/}/$out_dir"
mkdir -p "$narr_abs" 2>/dev/null || true

prompt="/narrative This session is ending ($reason). Write the narrative for the conversation above into $out_dir/. If a narrative for this session was already filed earlier in this conversation, or the session did no substantive work, write nothing and say why. For git in this run use $git_wrapper <repo-dir> <log|show|status|diff> [args]; git -C and file-writing git options are denied. Run the checker as $checker <file>."

model_args=()
[[ -n "$model" ]] && model_args=(--model "$model")
launcher=(nohup)
command -v setsid >/dev/null 2>&1 && launcher=(setsid nohup)

cd "$root" || exit 0
# The fork must not inherit this session's identity, or it would attach to the ending session.
# shellcheck disable=SC2016  # the bash -c body is expanded by the child shell, not here
NARRATIVE_HOOK_CHILD=1 "${launcher[@]}" env \
  -u CLAUDECODE -u CLAUDE_CODE_CHILD_SESSION -u CLAUDE_CODE_SESSION_ID -u CLAUDE_PID \
  -u CLAUDE_CODE_MESSAGING_SOCKET -u CLAUDE_CODE_MESSAGING_TOKEN -u CLAUDE_CODE_SESSION_ATTENDED \
  -u CODEX_COMPANION_TRANSCRIPT_PATH -u AI_AGENT \
  bash -c '
  sleep "$1"; shift
  read -ra bin <<< "$1"; sid="$2" narr="$3" prompt="$4" git_wrapper="$5" checker="$6"; shift 6
  "${bin[@]}" -p "$prompt" --resume "$sid" --fork-session \
    --setting-sources user,project "$@" --permission-mode dontAsk \
    --allowedTools "Read" "Glob" "Grep" "Skill(narrative)" "Bash(ls *)" "Bash(date *)" \
      "Bash($git_wrapper *)" "Bash($checker *)" "Edit(/$narr/**)" "Write(/$narr/**)"
  echo "exit=$?"
' _ "${NARRATIVE_DELAY:-3}" "${NARRATIVE_CLAUDE_BIN:-claude}" "$sid" "$narr_abs" "$prompt" \
  "$git_wrapper" "$checker" "${model_args[@]}" > "$log" 2>&1 < /dev/null &

exit 0
