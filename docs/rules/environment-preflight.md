# Environment Preflight

**Source:** `rules/environment-preflight.md`
**Activation:** Automatic — loaded when placed in `.claude/rules/`.

Before any plan, deploy check, state read or cloud lookup, read the live identity from the provider, read the selected environment, and assert they match; stop on mismatch.
Runs in the main thread, never delegated, because its output decides which environment every later step touches.

The project procedure goes in `.claude/rules/environment-preflight.local.md`, which replaces the generic steps; an AWS + Terragrunt example is in `examples/overlays/aws-terragrunt/`.
An optional `SessionStart` hook, `scripts/defensive-protocol/hooks/aws-session-check.sh` (install with `--with aws-session-check`), prints the SSO token expiry of the active profile — the cache file named after its `sso_session` or `sso_start_url` — for visibility, and always exits 0.
