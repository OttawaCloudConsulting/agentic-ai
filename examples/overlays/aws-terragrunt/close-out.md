# close-out overlay — AWS + Terragrunt

Copy to `.claude/overlays/close-out.md`. Read by `/close-out`.

| Value | Setting |
|---|---|
| `iac_root` | `<iac-repo>/` |
| `fmt` | `terraform fmt -check -recursive` |
| `validate` | `terragrunt run --all validate` |
| `plan` | `terragrunt run --all plan` |
| `repos` | `<iac-repo>`, `<modules-repo>`, `<config-repo>` |
| `preflight` | `yes` |

Environment selection: export `TG_NAME=<environment>` after the preflight passes.
