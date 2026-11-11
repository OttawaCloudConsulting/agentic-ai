# /close-out

**Source:** `skills/close-out/`
**Command:** `/close-out`
**Activation:** Manual only (`disable-model-invocation: true`).

## Purpose

End-of-change verification for a Terraform, Terragrunt or OpenTofu change, ending in one line: `CLOSE-OUT: … verdict: VERIFIED | BLOCKED-<reason>`.
Never applies.

## Steps

Environment preflight (when the overlay requires it) → format check → validate and plan → baseline comparison in a `git worktree` of the repo holding the change (never `stash`) → targeted `progress.txt` edit → verdict.

## Project overlay

Commands and repo layout come from `.claude/overlays/close-out.md` (template: `examples/overlays/aws-terragrunt/close-out.md`).
Without an overlay the skill stops and asks; it does not guess commands.
See [OVERLAYS.md](../OVERLAYS.md).

## Depends on

`rules/environment-preflight.md` (plus a `.local.md` overlay) and `rules/plan-document-writes.md`.
