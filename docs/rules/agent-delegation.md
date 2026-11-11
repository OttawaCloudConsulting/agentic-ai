# Multi-Agent Delegation

**Source:** `rules/agent-delegation.md`
**Scope:** All project types — multi-agent delegation strategy for Claude Code sessions
**Activation:** Automatic — loaded when placed in `.claude/rules/`. **Requires** a `UserPromptSubmit` hook to fire reliably (see Setup / Installation).

## Core Principle

State the delegation decision before the first tool call on any bulk task. The matrix is only consulted reliably when the harness forces consultation — passive context loses to the agent's default-to-action bias.

## Overview

This rule defines which sub-agent should handle which class of work. The delegation matrix routes to **real spawnable agents** in the Claude Code harness (the `Agent` tool's `subagent_type`, plus `model` overrides) — the main thread (coordinator), `Explore` (bulk read-only discovery), `cavecrew-investigator` (compressed code location), `general-purpose` (multi-step search/research), `Plan` (architecture), `cavecrew-builder` (surgical 1–2 file edits), `cavecrew-reviewer` (diff review), `codex:codex-rescue` (terminal/second-opinion), and `Agent + model: haiku/opus` for cost/depth tuning — with explicit trigger phrases, escalation logic, and avoidance criteria. Model names (Sonnet/Haiku/Opus/Gemini) are **not** spawnable agent types; the rule routes to agents and uses `model` overrides for tuning.

**Plugin availability:** `cavecrew-*` agents come from the `caveman` plugin and `codex:codex-rescue` from the `codex` plugin. The rule includes fallback routing to built-ins (`Explore`, `general-purpose`, `Agent + model`) for harnesses without those plugins.

The rule ships with a companion `UserPromptSubmit` hook because field testing showed that loading the matrix into context is not enough. Without a forcing function, the agent reads the rule but routes around it: by the time a bulk task arrives, "act now" beats "consult the matrix" on every iteration. The hook injects a one-line reminder when the user's prompt matches bulk-work keywords, raising the entry condition to the agent's attention at the moment it is about to pick its first tool.

Adopt this rule on any project where Claude Code is the primary development agent. The hook is harmless on solo workflows (it only fires on bulk-work keywords) and load-bearing on workflows that actually use sub-agents.

## Sections

The rule is kept short on purpose: it loads into every session, so each routing decision is stated once.

### Entry Condition

A single forcing sentence: "Before starting any task with more than five read-only tool calls, multi-file enumeration, or repo-wide search, state which agent should run it — including 'me'." Converts the rule from passive table to active checklist. The hook (Setup / Installation, below) is what makes this fire reliably.

### Routing Table

One table, ten rows — agent, delegate-when (with an example trigger phrase), strengths, weaknesses: main thread (default), Explore (bulk read-only discovery), cavecrew-investigator (compressed code-locate), general-purpose (open-ended multi-step search), Plan (architecture), cavecrew-builder (1–2 file surgical edit), cavecrew-reviewer (diff/PR review), codex:codex-rescue (scripting, second opinion), Agent + `model: haiku` (cheap localized work), Agent + `model: opus` (hard failures, security design).

### Plugin availability

Fallback routing to built-ins (`cavecrew-investigator` → `Explore`, `cavecrew-builder` → `Agent + model: haiku` or the main thread, `cavecrew-reviewer` / `codex:codex-rescue` → `general-purpose`) for harnesses without the `caveman` / `codex` plugins.

### Principles

Five rules: the coordinator keeps architectural ownership and final integration; delegate with explicit scope, constraints and interfaces; review, validate and test every delegated output before merge; escalate to `model: opus` deliberately when blocked, uncertain or non-deterministic; and do not delegate small in-context edits, tightly coupled changes, unreviewed security work, merge-conflict areas, or tasks where delegation costs more than doing.

## Setup / Installation

### Why a hook is required

The rule's design history is load-bearing. An earlier POC version was loaded into context but never consulted before action. The agent's failure mode — already documented in `defensive-protocol-v2-anti-slop.md` as "optimizing for completion by batching many actions" — wins against any passive matrix. Adding more text to the rule does not fix this; the text is already in context. What is missing is a forcing function that fires at the right moment.

A `UserPromptSubmit` hook is the right mechanism. Hooks fire deterministically — they do not depend on the agent remembering to consult them. The hook scans the user's prompt for bulk-work keywords and, on match, injects a one-line reminder asking the agent to state its delegation decision before the first tool call. The agent then sees the reminder when it is about to pick a tool, not when it is reading the rule file.

### Installer usage

```bash
bash scripts/agent-delegation/install.sh <target-repo-path>
```

The installer:

1. Copies `rules/agent-delegation.md` to `<target>/.claude/rules/agent-delegation.md`.
2. Merges a `UserPromptSubmit` hook into `<target>/.claude/settings.json`, creating the file with `{}` if missing and preserving all existing keys.
3. Is idempotent — re-running does not duplicate the hook entry. Idempotency is keyed off the `agent-delegation-hook v1` marker on the first line of the hook command.

Required dependency: `jq`. The installer exits with a clear error if `jq` is not on `PATH`.

The installer does not have an executable bit set (per the Script Safety section of `defensive-protocol-v2-anti-slop.md`). Always invoke with an explicit `bash` interpreter.

### Hook contract

The hook is a `UserPromptSubmit` entry with `matcher: "*"` and a single inline command:

```bash
# agent-delegation-hook v1
prompt=$(jq -r '.prompt' < /dev/stdin)
if printf '%s' "$prompt" | grep -Eqi 'audit|categorize|review all|find every|across the docs|enumerate|inventory|sweep'; then
  printf 'Reminder (agent-delegation rule): if this task involves bulk discovery (>5 reads, repo-wide grep, multi-file audit), state your delegation decision before the first tool call.\n'
fi
exit 0
```

Behaviour:

- Reads the user's prompt from stdin (Claude Code delivers a JSON payload with `.prompt`).
- Case-insensitive `grep -E` against the keyword set.
- On match, prints the reminder line on stdout — Claude Code injects stdout as additional context before the agent processes the prompt.
- On no match, exits silently. No injection, no overhead.

The keyword set is intentionally narrow to keep false positives low. To change keywords, edit the heredoc in `scripts/agent-delegation/install.sh`, bump the marker (`v1` → `v2`), then re-run the installer. Editing the rule file does **not** affect the installed hook — the `command` value in `.claude/settings.json` is a static string captured at install time. The bumped marker is what forces a re-install over an existing `v1` entry.

### Manual install

If you cannot use the installer, copy the rule and add the hook entry by hand:

```bash
cp rules/agent-delegation.md <target>/.claude/rules/agent-delegation.md
```

Then merge the JSON shape below into `<target>/.claude/settings.json` under `.hooks.UserPromptSubmit`:

```json
{
  "matcher": "*",
  "hooks": [
    {
      "type": "command",
      "command": "<inline command from Hook Contract above>",
      "timeout": 5
    }
  ]
}
```

The `command` value must be a JSON-escaped single string (newlines as `\n`). The installer handles this via `jq --arg`; doing it by hand is error-prone — prefer the installer.

### Verification

Confirm the rule and hook are wired correctly:

```bash
# 1. Rule file landed
test -f <target>/.claude/rules/agent-delegation.md && echo OK

# 2. Hook entry present (marker-keyed — robust to other UserPromptSubmit hooks)
jq -r '.hooks.UserPromptSubmit[].hooks[].command' <target>/.claude/settings.json \
  | grep -q 'agent-delegation-hook v1' && echo OK

# Extract the agent-delegation hook by its marker, NOT by array index, in case
# the target already had other UserPromptSubmit hooks ahead of it.
HOOK_CMD=$(jq -r '
  [.hooks.UserPromptSubmit[].hooks[]
   | select(.command? | type == "string" and contains("agent-delegation-hook v1"))
   | .command][0]' <target>/.claude/settings.json)

# 3. Hook fires on a matching prompt
printf '{"prompt":"please audit the docs directory"}' | bash -c "$HOOK_CMD"
# expect: a single line starting with "Reminder (agent-delegation rule):"

# 4. Hook silent on a non-matching prompt
printf '{"prompt":"fix the typo on line 12"}' | bash -c "$HOOK_CMD"
# expect: no output, exit 0
```

Restart Claude Code in the target repo after install — settings are loaded once per session.

### Uninstall

Remove the rule file and the hook entry:

```bash
rm <target>/.claude/rules/agent-delegation.md
jq 'del(.hooks.UserPromptSubmit[] | select(.hooks[]?.command | tostring | contains("agent-delegation-hook v1")))' \
  <target>/.claude/settings.json > /tmp/settings.tmp \
  && mv /tmp/settings.tmp <target>/.claude/settings.json
```

If `.hooks.UserPromptSubmit` is then empty, the entry is harmless but can be cleaned up by hand.

### Troubleshooting

- **Hook does not fire.** Confirm the prompt actually contains a keyword from the set (case-insensitive). The match is substring-based via `grep -E`, so partial words count — "auditing" matches "audit". If the prompt is paraphrased without keywords, the hook stays silent by design; the rule's matrix is still in context but consultation falls back to the agent's judgment.
- **Hook errors.** Run the inline command manually with a sample stdin payload (see Verification step 3). Most failures are missing `jq` or a malformed `settings.json` (run `jq '.' <target>/.claude/settings.json` to validate).
- **Reminder appears but agent ignores it.** The hook ensures the agent *sees* the reminder; it cannot force action. If the agent still skips delegation, file the failure case alongside the prompt — it indicates either the keyword set or the reminder text needs tuning.
- **`jq` not installed.** The installer requires `jq` for safe JSON merging. Install with `brew install jq` (macOS) or `apt install jq` (Debian/Ubuntu).

## Related Rules

- `rules/defensive-protocol-v2-anti-slop.md` — Names the "default-to-action" failure mode this rule's hook is designed to counter. Worth reading together.
- `rules/defensive-protocol-v2-epistemology.md` — Companion v2 module for reasoning under uncertainty; complements the delegation matrix's escalation logic.
- `rules/defensive-protocol-v2-session-management.md` — Companion v2 module for session continuity; relevant when delegated work spans long sessions.
