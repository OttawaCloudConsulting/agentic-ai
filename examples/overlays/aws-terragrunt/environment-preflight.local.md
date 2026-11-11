# Environment Preflight — AWS + Terragrunt (overlay)

> Project procedure for `environment-preflight.md`. Copy to `.claude/rules/environment-preflight.local.md` and edit the values in angle brackets.

## Procedure

1. `aws sts get-caller-identity --query Account --output text` — the account the current credentials resolve to.
2. Confirm `AWS_PROFILE` is the profile intended for that account and role.
3. `ls <config-dir>/` — the environment names (`TG_NAME` values) valid on the current branch; the list depends on the branch.
4. Assert the account from step 1 is the account mapped to the intended environment in `<environment-to-account table>`.
   `TG_NAME` is validated for format only; it does not select the account.

## Read-only profile limits

`<read-only profile pattern>` profiles have no Secrets Manager access and no ECS `execute-command`.
An `AccessDenied` there means ask for the authorised profile; do not retry.
