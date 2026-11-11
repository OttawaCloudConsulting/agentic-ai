---
name: start-feature-auto
description: Automated feature implementation. Reads project context, writes a structured plan to progress.txt NOTES, then implements the feature without waiting for user confirmation. Only invoke when the user explicitly requests autonomous feature implementation. Do NOT use for review or planning only — use /start-feature for the interactive version with a human-in-the-loop checkpoint.
---

# /start-feature-auto — Automated Feature Implementation

Reads project context, persists a structured plan to `progress.txt`, then implements the feature
autonomously. All pre-work context is written to NOTES before implementation begins so the record
is complete regardless of outcome. After implementation the change set is reviewed by Codex; valid
findings are refactored and re-tested, and the feature closes only when every gate has evidence.

This command is the orchestrator. Two sub-agents do the bulk work (installed to `.claude/agents/`;
see `docs/AGENTS.md` in the toolkit repository):

- `feature-planner` (read-only) — requirements, codebase scan, execution-model recommendation
- `feature-implementer` — implementation for the sub-agent and team routes

The orchestrator owns every `progress.txt` edit, following `.claude/rules/plan-document-writes.md`:
read immediately before editing, targeted `Edit` (never `Write`), re-read after. It also owns every
Codex call and every user hand-off. Spawn agents by `subagent_type` with no `model` parameter —
frontmatter sets model and effort.

## Rules

- **Never skip reading progress.txt** — it is the source of truth for what to work on.
- **Never start a feature if another is `[~]`** — one feature at a time.
- **Write NOTES before implementing** — context must be persisted before any code changes.
- **Follow `docs/ARCHITECTURE_AND_DESIGN.md` for design decisions** — it is the authoritative
  spec; `prd.md` defines requirements and acceptance criteria.
- **`progress.txt` header constraints override skill defaults** — an execution model, forbidden
  local commands, authorized actions and user hand-offs stated in the header win over this command.
- **Every requirement line under a feature is a close gate** — including gates the line references
  by ID from the header (for example `G1-G9`). `[x]` requires evidence for every line.
- **Codex-review before closing** — review the completed change set; refactor findings you judge
  valid, then re-test. Reality is the arbiter: do not apply a finding you cannot confirm against the
  code, and do not close on an unaddressed valid P1/P2 finding.
- **Close only when every gate has evidence** — at a user hand-off, record `AWAITING` and leave `[~]`.

## Step 1 — Read progress.txt

Directory argument: `$ARGUMENTS`. If one is given, read `progress.txt`, `prd.md` and
`docs/ARCHITECTURE_AND_DESIGN.md` from that directory; otherwise from the current directory.

If `progress.txt` does not exist, stop and tell the user to run `/create-prd` first.

Read `progress.txt`, including the header comment lines (they carry constraints and named close
gates that apply to every feature), and identify:

- Any feature currently marked `[~]` (in progress) — if found, resume that feature
- The next feature marked `[ ]` (pending) — if no `[~]` exists

If all features are marked `[x]`, report that all planned features are complete and stop.

**Resuming a `[~]` feature:** read its NOTES and resume after the last field written, checking in
this order:

| NOTES state | Resume at |
|---|---|
| `CODEX REVIEW` recorded | Step 9, at the first gate without evidence (typically an `AWAITING` hand-off the user has since completed; ask for or read its output) |
| `CODE COMPLETE` recorded, no `CODEX REVIEW` | Step 7 |
| `INCOMPLETE` recorded, or `EXECUTION` set to a model | Step 6, with the recorded `EXECUTION`, `STREAMS` and `BASE` values unchanged |
| `EXECUTION` missing or still `TBD` | Step 2 |

When resuming at Step 6 or Step 7, spawn the planner only to recover the acceptance criteria,
`CHECKS` and `FORBIDDEN` that the implementer and the review need; do not write its output to NOTES.

## Step 2 — Plan (feature-planner)

If `prd.md` does not exist, stop and tell the user to run `/create-prd` first.

Spawn `feature-planner` with:

- `feature` — id and title from Step 1
- `progress_path`, `prd_path` — absolute paths
- `architecture_path` — absolute path to `docs/ARCHITECTURE_AND_DESIGN.md`, or `absent`
- `header_constraints` — the `progress.txt` header lines from Step 1, verbatim

It reads the PRD and architecture doc, scans the codebase, and returns NOTES-ready fields, the
acceptance criteria, an EXECUTION recommendation, the `CHECKS` to run and any `FORBIDDEN` commands. The orchestrator does not read `prd.md` or the
architecture doc in full itself.

If it returns `STATUS: blocked`, stop and report which feature must be completed first.

## Step 3 — Review the plan

Check the planner's return before persisting it:

- every field present; acceptance criteria non-empty
- `FILES IDENTIFIED` plausible for the summary
- if the header fixes the execution model, use it
- for `sub-agent` and `team`: a worktree contains only the session's own repository, cut from its
  default branch. Use **inline** instead when a `TARGET REPOS` entry is not the session's repo, the
  working directory is not a git repo, or the work must land on a named or unmerged branch — and say
  so in the rationale.

## Step 4 — Write NOTES entry

Mark the feature `[~]` and write the following NOTES block to `progress.txt` before any
implementation begins:

```
NOTES: Started YYYY-MM-DD.
       SUMMARY: [1-2 sentence description of what this feature builds and why].
       FILES IDENTIFIED: [comma-separated list from codebase scan]
       KEY DECISIONS: [#N summary; #M summary — from docs/ARCHITECTURE_AND_DESIGN.md]
       DEPENDENCIES: [feature and external deps; "None" if absent]
       BASE: [repo — `git rev-parse HEAD` before any change; one per target repo]
       EXECUTION: [TBD — filled by Step 5]
```

If resuming a `[~]` feature with an incomplete NOTES block, append only the missing fields.

## Step 5 — Record the execution model

| Signal | Execution model |
|---|---|
| 1–3 files, single component, straightforward criteria | **Inline** — proceed directly |
| 4–8 files, self-contained concern, or unfamiliar codebase area | **Sub-agent** — single isolated agent in a worktree |
| Multiple independent components with no shared state between work streams | **Team** — one agent per work stream, results merged |

Update the `EXECUTION:` field in NOTES with the planner's recommendation (as adjusted in Step 3)
and its one-line rationale before proceeding. For `team`, also record the planner's streams as
`STREAMS: [stream — files; ...]`, so a resumed run dispatches the same streams.

## Step 6 — Implement

Execute using the model recorded in NOTES:

**Inline:** Implement directly in the main thread. Follow the architecture doc, write code, then run
the checks the feature's requirement lines and the header name. Run no command the header forbids.
Read check output directly, not through a sub-agent summary.

**Sub-agent:** Spawn one `feature-implementer` with `isolation: "worktree"`. Pass `scope`, `files`,
`requirements`, `acceptance_criteria`, `key_decisions`, `architecture_path` and `checks` (the
planner's `CHECKS` and `FORBIDDEN`). It commits its work as one commit on the worktree branch;
merge that branch into the session's branch.

**Team:** Spawn one `feature-implementer` per stream from `STREAMS`, in parallel, each with
`isolation: "worktree"` and the full input contract scoped to that stream: `scope` (the stream),
`files` (the stream's files), the `requirements` and `acceptance_criteria` that stream delivers,
`key_decisions`, `architecture_path` and `checks`. Merge each returned branch and resolve any
conflicts.

Check each implementer's `ACCEPTANCE` table and `CHECKS` before Step 7.
When every criterion is met and the checks pass, append `CODE COMPLETE: [N files changed; tests:
pass/fail; lint: pass/fail]` to NOTES (`tests` and `lint` mean the checks the header maps to them,
if any). Otherwise append `INCOMPLETE: [criteria not met, failing checks]`, leave the feature `[~]`
and report (see Error Handling). If an implementer fails
twice on the same scope, re-spawn it once with `model: "opus"` — the one exception to "no `model`
at spawn".

## Step 7 — Codex review of the completed change set

After implementation finishes and the checks pass, review the work with Codex **before** closing the
feature. Codex is an independent engine — a second pass that catches what the implementing context
is blind to.

1. **Assemble the change set.** Collect the feature's changed files and the acceptance criteria from
   the planner's return. Compare HEAD with the `BASE` recorded in NOTES for each target repo: merged
   implementer commits are reviewed with `--commits <BASE>..HEAD`, uncommitted inline work with
   `--diff`, and a repo with both gets two runs.

2. **Write a review brief**: the change set (or the list of changed files for Codex to read
   directly), the acceptance criteria, and the instruction to return **severity-tagged** findings
   (`P1` / `P2` / `P3`, the wrapper's scale), each as `file:line — problem → fix`, plus a one-line
   verdict. Ask Codex to verify against the real source, not the diff alone.

3. **Run Codex** with the hardened wrapper — do NOT hand-roll `codex exec` (an open stdin hangs
   the process, and a review must never run in a writable sandbox):

   ```bash
   git add -N <each new file the feature created>   # intent-to-add: include them in --diff
   bash .claude/scripts/codex-review.sh --diff \
     -p "Acceptance criteria: <paste from brief>. Verify against the real source, not the diff alone."
   bash .claude/scripts/codex-review.sh --commits <BASE>..HEAD \
     -p "Acceptance criteria: <paste from brief>. Verify against the real source, not the diff alone."
   ```

   Add `-C <repo>` when the feature's code is in a sibling repo or the workspace root is not a git
   repo. The wrapper reviews the working diff. Untracked files are **not** sent unless marked
   intent-to-add (above) or `--include-untracked` is given, because they leave the machine; an
   `UNTRACKED-WITHHELD: N` line on stdout means N files were left out — if any of them belong to
   the feature, add them with `git add -N` and re-run. It pipes the prompt on a closed stdin (no
   hang), enforces a timeout, runs `-s read-only`, prints P1/P2 findings, a `SUMMARY` line whose
   `full=` file holds every finding including P3, and ends with `VERDICT: PASS` / `VERDICT: FAIL`.
   Exit 0 = PASS, 1 = FAIL, **2 = review failed (timeout / codex error) — treat as "no verdict",
   never infer PASS**. For a commit-range or very large review: `--commits <base>..HEAD -t 600`.

   Alternative: the `codex:codex-rescue` agent (harness-native; same independent engine).

4. **Triage every finding** — read the `full=` file from the `SUMMARY` line for P3s, then delete
   it. If there is no `SUMMARY` line (missing verdict, or FAIL with no parsed P1/P2), stdout already
   is the full reply. For each finding, decide and record:
   - **VALID** — real, in-scope, and confirmed against the code (correctness, security, a missed
     acceptance criterion, a second-order break).
   - **REJECTED** — false positive, out of scope for this feature, or pure style with no behavior
     change. Record a one-line reason.

   Do not auto-apply Codex output. A finding you cannot reproduce in the code is REJECTED with that
   noted. If unsure whether a finding is valid, re-read the implicated code before deciding.

## Step 8 — Refactor on valid findings (conditional)

- **No valid findings** (clean review, or only REJECTED findings): skip refactoring and go to Step 9.
- **Valid findings exist:** address them using the execution model recorded in NOTES (inline, or a
  `feature-implementer` given the findings as its scope). Stay within the feature's scope.
  Prioritize P1/P2 over P3. After refactoring:
  1. Re-run the checks; they must pass.
  2. Optionally re-run Codex **once** to confirm the valid findings are resolved (cap re-reviews at
     one to avoid loops). If a valid P1/P2 finding remains unresolved, do **not** close — leave the
     feature `[~]` and report (see Error Handling).

## Step 9 — Close the feature

1. Append to the feature's NOTES block in `progress.txt` (skip lines already present on resume):

   ```
          CODEX REVIEW: [N findings — P1/P2/P3 counts; X valid, Y rejected (one-line reasons)].
          REFACTOR: [what changed to resolve valid findings; re-test result — or "none (review clean)"].
   ```

2. Work through every requirement line and header gate in order. For each, append its evidence
   (command and result, branch, commit SHA, review verdict, recorded result):

   ```
          GATES: [gate or line — evidence; ...]
   ```

3. If a gate is a user hand-off (header-listed, for example PR creation, CI run, merge, deploy),
   stop there. Append the line below, leave the feature `[~]`, and send the HAND-OFF report:

   ```
          AWAITING: [gate — what the user must do and what output to return]
   ```

   ```
   HAND-OFF: Feature X.Y — [Title]

   DONE: [gates with evidence]
   AWAITING: [gate — user action]
   RESUME: run /start-feature-auto after the user action; it continues at this gate
   ```

4. When every line has evidence, append `Completed YYYY-MM-DD.`, change the status from `[~]` to
   `[x]`, and report:

   ```
   COMPLETED: Feature X.Y — [Title]

   SUMMARY: [From NOTES]
   EXECUTION MODEL: [inline | sub-agent | team]
   FILES CHANGED: [list]
   CODEX REVIEW: [X valid / Y rejected; refactored: yes/no]
   NEXT FEATURE: Feature X.Z — [Title] (run /start-feature-auto to continue)
   ```

## Error Handling

- **`feature-planner` or `feature-implementer` not installed** (the spawn fails with an unknown
  `subagent_type`): stop before Step 2. Tell the user to run
  `bash scripts/claude-toolkit/install.sh <project>` from the toolkit and restart the session; do
  not substitute `general-purpose`, which lacks the agents' tool limits.
- **Missing `progress.txt` or `prd.md`:** Stop immediately. Tell the user to run `/create-prd`
  first.
- **Feature has a blocker dependency:** If a required preceding feature is not `[x]`, stop.
  Report which feature must be completed first.
- **Sub-agent or team agent fails:** Record the failure in NOTES. Leave the feature as `[~]`.
  Report the failure with enough detail for the user to decide how to proceed.
- **Implementation does not satisfy acceptance criteria:** Any `no` row in an `ACCEPTANCE` table
  (or, for inline, any unmet criterion) means no `CODE COMPLETE`. Record what is missing in NOTES
  under `INCOMPLETE:`. Leave as `[~]` and report to the user; a resumed run continues at Step 6.
- **Codex unavailable or the review command fails:** Non-fatal. Record
  `CODEX REVIEW: skipped (codex unavailable — <reason>)` in NOTES, flag it plainly in the report,
  and continue to Step 9. Never infer a clean review from one that did not run.
- **Valid P1/P2 finding unresolved after the refactor pass:** Do not mark `[x]`. Record the finding
  and the attempted fix in NOTES under `REFACTOR:`. Leave the feature `[~]` and report.
- **Missing `docs/ARCHITECTURE_AND_DESIGN.md`:** Proceed using `prd.md` alone. Note the absence
  in NOTES.
