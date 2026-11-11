# verify-deploy overlay — AWS ECS

Copy to `.claude/overlays/verify-deploy.md`. Read by `/verify-deploy`.

| Value | Setting |
|---|---|
| `ci` | `azure-devops` or `github-actions` |
| `ci_lookup` | `<MCP tool or CLI command, with pipeline or workflow name>` |
| `pin_file` | `<config-repo>/<environment>/<service>.tfvars` |
| `pin_variable` | `<image digest variable>` |
| `cluster` | `<cluster naming rule, e.g. derived from the environment>` |
| `service` | `<service naming rule>` |
| `container` | `<container name>` |
| `preflight` | `yes` |
