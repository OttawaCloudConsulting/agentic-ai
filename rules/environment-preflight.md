# Environment Preflight

> Assert the live identity before any action that reads or changes a cloud environment.
> Generic rule; the project-specific procedure lives in an overlay rule
> (`.claude/rules/environment-preflight.local.md`). Example overlay:
> `examples/overlays/aws-terragrunt/environment-preflight.local.md` in the toolkit repo.

## When

Before any infrastructure `plan`, deploy verification, state read, or cloud API lookup.
Once per target environment per session, and again after any credential or profile change.

## Procedure

1. **Read the live identity** from the provider, never from configuration or memory (for example the account or subscription the current credentials resolve to).
2. **Read the selected environment** — the variable, directory or workspace that names which environment the next command targets.
3. **Assert they match.** An environment selector that is only validated for format does not select the account; a valid selector on the wrong credentials reads and writes the wrong environment, silently.
4. **On mismatch, stop** and report both values. Do not switch credentials yourself unless the user asked for that environment in this session.

If `.claude/rules/environment-preflight.local.md` exists, its procedure replaces steps 1–3.

## Never delegated

Run the preflight in the main thread, not in a sub-agent.
Its output decides which environment every later step touches, and a summarised result hides the value that matters.
Delegated agents receive the verified identity as an input.

## Read-only credentials

Record what the project's read-only credentials cannot do (for example secrets access or remote exec) in the overlay.
An access-denied error under read-only credentials means "use the authorised profile, with the user's permission", not "retry".

## Session-start check (optional)

A `SessionStart` hook may print credential state for visibility, for example `scripts/defensive-protocol/hooks/aws-session-check.sh`.
It must read local files only and exit 0: a `SessionStart` hook cannot block the session, and an expired credential is not a reason to block.
It does not replace the procedure above.
