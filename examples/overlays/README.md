# Overlays

Neutral templates for the project-specific half of generic toolkit components.
The convention is described in [docs/OVERLAYS.md](../../docs/OVERLAYS.md).

| Template | Copy to | Used by |
|---|---|---|
| `aws-terragrunt/environment-preflight.local.md` | `.claude/rules/environment-preflight.local.md` | `rules/environment-preflight.md`, `/close-out`, `/verify-deploy` |
| `aws-terragrunt/close-out.md` | `.claude/overlays/close-out.md` | `/close-out` |
| `aws-terragrunt/verify-deploy.md` | `.claude/overlays/verify-deploy.md` | `/verify-deploy` |

Filled-in overlays hold project values (account mappings, repo names, pipeline names) and stay in the consuming workspace; never commit them here.
