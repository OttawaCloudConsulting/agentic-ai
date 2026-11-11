---
name: verify-deploy
description: >
  Verify that a container deployment actually landed the intended image: nothing unpushed,
  a CI build started after the push, the running service's task definition carries the
  pinned image digest, and no stopped task is failing. Ends in DEPLOYED-VERIFIED or
  BLOCKED-<reason>, never a guess. Use when a "successful" pipeline needs proof that it
  deployed the intended image — catches the recurring case of an unpushed commit making a
  build look green while deploying nothing. CI provider, pin location and service selectors
  come from .claude/overlays/verify-deploy.md. Currently implements AWS ECS. Do NOT use to
  deploy anything — this skill only reads.
disable-model-invocation: true
---

# /verify-deploy — Deploy Verification

## Project overlay

Read `.claude/overlays/verify-deploy.md` first; template: `examples/overlays/aws-terragrunt/verify-deploy.md` in the toolkit repo.

| Value | Meaning |
|---|---|
| `ci` | `azure-devops` or `github-actions` |
| `ci_lookup` | How to find the build for a branch (MCP tool, CLI command, pipeline name) |
| `pin_file`, `pin_variable` | Where the deployed image digest is declared |
| `cluster`, `service`, `container` | Service selectors, or how to derive them from the environment |
| `preflight` | `yes` if `rules/environment-preflight*.md` must run before AWS calls |

**Inputs are declared, never guessed.** If a selector is absent or resolves to more than one candidate, stop and ask.

## Rules

1. **Read only.** No deploy, apply, restart or scale action.
2. **Preflight** before any cloud call when the overlay says so, in the main thread.
3. **Two states only.** `DEPLOYED-VERIFIED` needs the pushed commit's build to have succeeded, every selector resolved, the rollout complete, every running task on the pinned digest, and no failed task from the current deployment; anything else is `BLOCKED-<what could not be resolved>`.

## Steps

1. **Source is pushed** — `git status --porcelain --untracked-files=no`: uncommitted tracked changes give `BLOCKED-uncommitted-changes`.
   Then compare `git rev-parse HEAD` with a fresh read of the remote, `git ls-remote origin refs/heads/<branch>` (no fetch, nothing changes locally).
   Different or absent: `BLOCKED-unpushed-commits`. Call the matching SHA `<head>`.
2. **Successful build of that commit** — use `ci_lookup` to find the build for `<head>`; it must have completed successfully.
   None, a different commit, still running, or failed: `BLOCKED-no-successful-build-for-head`.
   - `azure-devops`: the ADO MCP `pipelines_build` tools, filtered by branch and pipeline; require `sourceVersion == <head>` and `result == succeeded`.
   - `github-actions`: `gh run list --branch <branch> --workflow <name> --json headSha,status,conclusion,createdAt`; require `headSha == <head>`, `status == completed`, `conclusion == success`.
3. **Preflight** (if required). Mismatch or expired credentials: `BLOCKED-identity`.
4. **Rollout** — `aws ecs describe-services --cluster <cluster> --services <service>`. Service not exactly one match: ask.
   Require exactly one deployment with `status: PRIMARY`, its `rolloutState: COMPLETED`, and `runningCount == desiredCount`.
   Otherwise: `BLOCKED-rollout-<state>` (for example `BLOCKED-rollout-IN_PROGRESS`).
5. **Digest** — read the pin from `pin_variable` in `pin_file`.
   - Configured: `aws ecs describe-task-definition` on the PRIMARY deployment's task definition; `<container>`'s image must reference the pinned digest.
   - Running: `aws ecs list-tasks --cluster <cluster> --service-name <service> --desired-status RUNNING`, then `describe-tasks`; every task's `containers[name==<container>].imageDigest` must equal the pin.
   Any mismatch: `BLOCKED-digest-mismatch`, naming the pinned digest and each differing one.
6. **Stopped tasks** — `aws ecs list-tasks --cluster <cluster> --service-name <service> --desired-status STOPPED`, then `describe-tasks --cluster <cluster>`.
   Consider only tasks whose `taskDefinitionArn` is the PRIMARY deployment's: a non-zero container `exitCode` or a failure `stoppedReason` gives `BLOCKED-task-failed`, even if step 5 matched.

## Verdict

Exactly one line:

```text
VERIFY-DEPLOY: <env> <cluster>/<service> — build: <id> · rollout: <COMPLETED|state> · running: <N/N on pin> · digest: <match|mismatch> · stopped-tasks: <clean|N failed> — verdict: <DEPLOYED-VERIFIED|BLOCKED-<reason>>
```
