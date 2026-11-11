# /verify-deploy

**Source:** `skills/verify-deploy/`
**Command:** `/verify-deploy`
**Activation:** Manual only (`disable-model-invocation: true`).

## Purpose

Prove that a container deploy landed the intended image, ending in `DEPLOYED-VERIFIED` or `BLOCKED-<reason>`.
Catches the recurring case of an unpushed commit making a pipeline look green while deploying nothing.
Read-only. Implements AWS ECS today.

## Steps

No uncommitted tracked changes and `HEAD` equals the remote branch (fresh `ls-remote`) → a successful CI build of that exact commit (Azure DevOps or GitHub Actions) → environment preflight → rollout complete (one PRIMARY deployment, `COMPLETED`, running = desired) → configured and running-task image digests vs the declared pin → stopped-task exit codes for the current deployment → verdict.

## Project overlay

CI lookup, pin file and variable, and service selectors come from `.claude/overlays/verify-deploy.md` (template: `examples/overlays/aws-terragrunt/verify-deploy.md`).
Absent or ambiguous inputs stop the skill with a question.
