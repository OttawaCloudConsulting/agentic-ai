---
name: investigate
description: Create a structured investigation for debugging unknowns. Use when asked to investigate an issue, find a root cause, debug a failure, or when saying "investigate this" or "find root cause."
---

# /investigate — Structured Debugging Investigation

Create and maintain a structured investigation file when debugging an unknown issue. Separates facts from theories, tracks multiple hypotheses, and records findings.

This command is the orchestrator.
The `investigator` sub-agent gathers evidence and tests theories; the orchestrator owns the user conversation, the environment preflight, both Codex reviews, every state-changing action, and closing the investigation.
Spawn the agent with `subagent_type: investigator` and no `model` parameter (frontmatter sets opus/high).

## Execution Steps

### Step 1 — Define the investigation

Ask or infer:

- **What is the symptom?** (error message, unexpected behavior, deployment failure)
- **Where was it observed?** (which file, stack, service, command)
- **When did it start?** (after which change, deploy, or action)

Create a slug from the topic (e.g., `circular-dependency`, `aurora-connection-timeout`, `lambda-permission-error`).

If the symptom involves a cloud environment and the project has `.claude/rules/environment-preflight*.md`, run that preflight here, in the main thread, and keep the verified identity (`env_profile`, `env_account`) for Step 3.
Preflight is never delegated.

### Step 2 — Create investigation file

Write `agents/investigations/[slug]/[slug].md`:

```markdown
# Investigation: [Title]

**Created:** YYYY-MM-DD
**Status:** Active
**Symptom:** [What's going wrong — exact error message or behavior]

## Facts
[Verified observations only. Each must cite evidence.]

- FACT: [observation] — verified by [how you confirmed it]

## Theories
[Plausible explanations. Maintain 3+ competing hypotheses when possible.]

1. **[Theory name]:** [explanation]
   - Evidence for: [what supports this]
   - Evidence against: [what contradicts this]
   - Test: [how to confirm or rule out]

2. **[Theory name]:** [explanation]
   - Evidence for:
   - Evidence against:
   - Test:

3. **[Theory name]:** [explanation]
   - Evidence for:
   - Evidence against:
   - Test:

## Tests Performed
[What was tried and what was observed.]

| # | Action | Expected | Actual | Conclusion |
|---|--------|----------|--------|------------|
| 1 | [what you did] | [what you expected] | [what happened] | [what this means] |

## Resolution
[Empty until resolved]

- **Root cause:**
- **Fix applied:**
- **Prevention:** [how to avoid this in future]
```

Fill the Symptom line and any facts the user already supplied.

### Step 3 — Investigate (agent loop)

If spawning `investigator` fails because the agent is not installed, stop: tell the user to run
`bash scripts/claude-toolkit/install.sh <project>` from the toolkit and restart the session. Do not
substitute `general-purpose`, which lacks the agent's tool limits and evidence rules.

1. **Hypotheses round.** Spawn `investigator` with `investigation_file` (absolute path), `round: hypotheses`, the symptom context from Step 1, and `env_profile` / `env_account` if preflight ran.
   It fills Facts and 3+ Theories and returns `STATUS: hypotheses_ready` with `IMPLICATED_FILES`.
2. **Codex review of the hypotheses** — before any cycles go into testing, run the review (see [Codex Review](#codex-review)) on the investigation file plus `IMPLICATED_FILES`. Ask Codex for:
   - hypotheses that are not actually distinct (same cause, different wording)
   - hypotheses contradicted by the recorded Facts
   - a missing hypothesis the recorded evidence supports
   - tests that cannot discriminate between the listed theories

   **Skip this substep entirely if codex is not available.**
3. **Test round.** Resume the same agent with `SendMessage` (`round: test`, `codex_findings` = the raw review output or the skip note).
   If the agent id is no longer available, spawn a fresh `investigator` with the same inputs — the file carries the state.
   The agent triages the findings into the file, then tests one theory at a time.
4. **Branch on the returned `STATUS`:**
   - `needs_action` — the agent needs a state-changing step it may not take.
     Present it to the user as `DOING` / `EXPECT` / `IF MISMATCH` using the returned `ACTION` and `EXPECT`.
     On approval, perform it in the main thread; then resume the agent with `action_result`.
     On refusal, resume the agent with `action_result: declined` so it picks another test.
   - `blocked` — report the `BLOCKER` and the investigation file path to the user; stop.
   - `resolved` — go to Step 4.

### Step 4 — Resolve

1. The agent has filled the Resolution section.
2. **Codex review of the resolution** — before closing, run the review on the completed investigation file plus `IMPLICATED_FILES`. Ask it to verify:
   - the root cause is supported by the recorded Facts and Tests Performed, not asserted
   - the fix addresses the root cause, not just the symptom
   - no competing hypothesis was left un-eliminated
   - Prevention is concrete and actionable, not a platitude

   Resume the agent with `codex_findings` to triage them.
   A root cause Codex shows is unsupported means the investigation stays `Active` — the agent returns to testing; continue at Step 3.4.
   **Skip this substep entirely if codex is not available.**
3. Applying the fix is a separate state-changing action: confirm with the user before making it, then record it under **Fix applied**.
4. Change Status from `Active` to `Resolved`
5. Report to the user:

```
INVESTIGATION RESOLVED: [title]

Root cause: [one sentence]
Fix: [what was changed]
Prevention: [how to avoid in future]
Codex review: [X valid / Y rejected — or "skipped (codex unavailable)"]

Full investigation: agents/investigations/[slug]/[slug].md
```

If the investigation is a **permanent learning** (likely to recur, non-obvious), suggest adding it to CLAUDE.md via the `/memory` command.

## Codex Review

Both review points (Step 3 hypotheses, Step 4 resolution) use the same mechanism. Codex is an
independent engine — a second pass on reasoning the investigating context is blind to, which is
exactly the confirmation bias the 3+ hypothesis rule exists to counter.

The review runs in the main thread, never inside the agent: it transmits files to an external
service, and that transmission stays visible here.

**Availability check — run it first.** The review is optional tooling, not a gate:

```bash
command -v codex >/dev/null 2>&1
```

If codex is absent, or `.claude/scripts/codex-review.sh` is missing, **skip the review and
continue**. Record `CODEX REVIEW: skipped (codex unavailable)` in the investigation file and say so
in the report. Never block an investigation on review-tooling absence, and never infer a clean
review from one that did not run.

**Run it** with the hardened wrapper in file mode — do NOT hand-roll `codex exec` (an open stdin
hangs the process, and a review must never run in a writable sandbox):

```bash
bash .claude/scripts/codex-review.sh \
  agents/investigations/[slug]/[slug].md [IMPLICATED_FILES...] \
  -p "This is a debugging investigation, not a code diff. Review the <Theories|Resolution> section against the recorded Facts and Tests Performed and the real source. <the bullet questions from the step>"
```

Pass the implicated source files alongside the investigation file so Codex can check claims against
the code rather than trusting the write-up.

Exit codes: `0` = PASS, `1` = FAIL (findings reported), **`2` = review failed (timeout / codex
error) — treat as "no verdict", never infer PASS**. On exit 2, treat it as unavailable: record the
reason and continue.

Alternative: the `codex:codex-rescue` agent (harness-native, same engine) when the `codex` plugin is
installed.

Stdout carries only P1/P2 findings, a `SUMMARY` line and the verdict; the `full=` file named in
`SUMMARY` holds every finding including P3. Pass that file to the investigator for triage and delete
it afterwards. If there is no `SUMMARY` line (missing verdict, or FAIL with no parsed P1/P2), stdout
already is the full reply.

**Triage every finding** — the investigator triages, not the orchestrator, and Codex output is never
auto-applied into the investigation file:

- **VALID** — reproducible against the recorded Facts/Tests or the real source
- **REJECTED** — false positive, out of scope, or unsupported; record a one-line reason

The triage outcome is recorded in the investigation file under the section that was reviewed.

## During Long Investigations

- The investigation file is the state; the agent writes to it every round, so it survives `/compact` or `/clear`
- Reference the file path when reporting: "See agents/investigations/[slug]/[slug].md for full details"
- The investigator's evidence rules (facts need evidence, 3+ hypotheses, record negative results, one change per test, cite sources) live in `.claude/agents/investigator.md`
