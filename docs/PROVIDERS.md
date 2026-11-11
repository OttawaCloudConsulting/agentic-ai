# Providers — one workspace, two model providers

A workspace can run Claude Code against the Anthropic API by default and against Amazon Bedrock on demand, without forking its settings.
The pattern: keep the normal settings files as they are, and layer a small provider file over them with `--settings` when Bedrock is wanted.

## Why `--settings`, not the shell

`env` in a settings file beats the shell environment.
If `~/.claude/settings.json` sets `CLAUDE_CODE_USE_BEDROCK` (to `0` or `1`), exporting a different value in the shell has no effect.
Select the provider with a settings file instead:

```bash
claude                                                # default provider
claude --settings .claude/providers/bedrock.json      # Bedrock for this session
```

## The provider file holds provider keys only

`--settings` adds a layer over the user, project and local settings files; it does not replace them.
So the provider file needs only what differs between providers:

```json
{
  "env": {
    "CLAUDE_CODE_USE_BEDROCK": "1",
    "AWS_REGION": "<region>",
    "AWS_PROFILE": "<profile Claude Code uses for Bedrock>",
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "<pinned inference profile>",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "<pinned inference profile>",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "<pinned inference profile>"
  },
  "awsAuthRefresh": "aws sso login --profile <profile>"
}
```

Add the 1M-context toggle here too if the session should use it.
Do **not** copy permissions, hooks or the rest of the local settings into it: a full copy drifts from the original, and every path rule in it changes meaning (next section).

Pin every model.
An unpinned alias can resolve to a model the account is not entitled to, and the session fails on its first request.

## Path rules change meaning in a `--settings` file

A permission rule path starting with a single `/` is anchored at the settings source:

| Rule in | `Edit(/config/**)` means |
|---|---|
| `.claude/settings.json`, `.claude/settings.local.json` | `<project root>/config/**` |
| a file passed with `--settings` | `<directory of that file>/config/**` |

`//path` is an absolute filesystem path in both.
A path rule copied from the local settings into a provider file therefore silently stops protecting what it protected before — one more reason the provider file carries no permissions.

## Finding the models to pin

Listed is not entitled: a model can appear in `list-inference-profiles` and still refuse `InvokeModel`.
`scripts/providers/check-models.sh` asserts the account first, lists the active inference profiles in each region, sends each a 1-token request under the identity Claude Code will use, and prints the models to pin:

```bash
bash scripts/providers/check-models.sh --account <12-digit id> --profile <profile> \
  --regions <region>[,<region>...] [--prefix global.anthropic] [--fallback-profile <list-only profile>]
```

`--list-only` skips the probes.
A probe costs a fraction of a cent per model and region.
