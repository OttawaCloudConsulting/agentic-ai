---
name: close-out
description: >
  Run the end-of-change verification for an infrastructure-as-code change: environment
  preflight, format check, validate and plan, a worktree-isolated baseline comparison, a
  targeted progress update, and a one-line VERIFIED or BLOCKED verdict naming exactly what
  was checked. Use when wrapping up a Terraform, Terragrunt or OpenTofu change and a
  repeatable, auditable close-out is needed. Project commands come from the overlay file
  .claude/overlays/close-out.md. Do NOT use for changes with no IaC component, or as a
  substitute for apply — this skill never applies.
disable-model-invocation: true
---

# /close-out — Close-Out for an IaC Change

Runs the verification sequence that sessions otherwise repeat by hand, and ends in a two-state verdict.

## Project overlay

Read `.claude/overlays/close-out.md` first.
It supplies the values below; the template is `examples/overlays/aws-terragrunt/close-out.md` in the toolkit repo.

| Value | Meaning | Example |
|---|---|---|
| `iac_root` | Directory the plan runs from, relative to the repo | `live/` |
| `fmt` | Format check command | `terraform fmt -check -recursive` |
| `validate` | Validate command | `terragrunt run --all validate` |
| `plan` | Plan command | `terragrunt run --all plan` |
| `repos` | Repos a change may live in (multi-repo workspaces) | `live`, `modules` |
| `preflight` | `yes` if `rules/environment-preflight*.md` must run first | `yes` |

If the overlay is missing, or a value needed for this change is absent, **stop and ask** for it.
Do not guess commands.

## Rules

1. **Preflight first** when the overlay says so: follow `.claude/rules/environment-preflight.local.md` (or the generic `environment-preflight.md`) in the main thread. Abort on mismatch.
2. **Never apply.** Verification ends at `plan`.
3. **Worktree, never stash.** Baseline isolation uses `git -C <repo> worktree add`; `git stash` disturbs intentional uncommitted work.
4. **The worktree lives in the repo that holds the change.** In a multi-repo workspace a worktree of the workspace root contains no IaC tree, and its comparison looks valid but is not.
5. **Cross-repo changes: state the skip.** If the change spans repos that cannot all be pinned at their own `HEAD`, skip isolation and say so.
6. **Plan documents are edited, not rewritten** (`rules/plan-document-writes.md`).

## Steps

1. **Preflight** (if required). Abort on mismatch: `BLOCKED-preflight`.
2. **Format check** — run `fmt` in the changed repo. List files that would change; this does not block, but it is reported.
3. **Validate and plan** — run `validate` then `plan` from `iac_root`, scoped to the changed unit when the change is narrow. Capture the plan summary. A failure is `BLOCKED-validate` or `BLOCKED-plan`, with the error quoted.
4. **Baseline isolation** — `git -C <repo> worktree add <tmp> <base-ref>`, re-run steps 2–3 there, compare against step 3, then `git -C <repo> worktree remove <tmp>`. If `<tmp>` exists, do not overwrite it: ask. Cross-repo and unpinnable: skip and state why.
5. **Progress update** — targeted edit of the active work item's `progress.txt` recording what was verified. If the file or the feature entry is missing, ask; do not invent one.
6. **Verdict** — exactly one line:

```text
CLOSE-OUT: <repo> <ref> — fmt: <pass|N files> · plan: <clean|N changes> · baseline: <compared|skipped: reason> — verdict: <VERIFIED|BLOCKED-<reason>>
```

`VERIFIED` requires preflight (if required), validate and plan to have run and passed.
Anything else is `BLOCKED-<what failed or could not run>`.
