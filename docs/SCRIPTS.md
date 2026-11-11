# Scripts Reference

Scripts are repo tooling bundles — shell scripts and supporting assets that perform automated workflows. Unlike commands and skills, scripts are not drop-in Claude Code content; they are copied into a repository's `scripts/` directory and invoked directly from the shell.

For Claude Code commands (slash-command markdown files), see [COMMANDS.md](COMMANDS.md).
For Claude Code skills (SKILL.md bundles), see [SKILLS.md](SKILLS.md).

## Quick Reference

| Script Bundle | Purpose | Details |
|---|---|---|
| Benchmark | Measure whether a skill produces better output than a baseline or previous version; issue a scored promotion verdict | [View](scripts/benchmark/README.md) |
| Agent Delegation | Install the `agent-delegation` rule and its `UserPromptSubmit` hook into a target Claude Code project | [View](../scripts/agent-delegation/README.md) |
| Defensive Protocol v2 | Install the Defensive Protocol v2 rules (anti-slop/epistemology/session-management trio + over-engineering gate) plus the hooks that enforce them (chmod hard-block, destructive-command gate, overwrite reminder, failure reminder, over-engineering pre-build reminder) into a target project | [View](../scripts/defensive-protocol/README.md) |
| Claude Toolkit | Install the gated project skill suite (flattened for discovery) plus battle-tested helper scripts (file-based `gcommit`, hardened Codex review wrapper, branch-sync, quiet runner, state digest, self-test) and two tool hooks (heredoc-commit block, markdown auto-fix) into a target project | [View](scripts/claude-toolkit/REFERENCE.md) |

## How Scripts Work

- Script bundles live in `scripts/<name>/` at the repository root
- Consumers copy the entire bundle to `scripts/<name>/` in their target repository
- Each bundle contains shell scripts plus a `README.md` entry point
- Scripts are invoked directly with an explicit interpreter — never via `./` or executable bit:

```bash
bash scripts/<name>/<script>.sh [flags]
```

### Bundle Structure

```
scripts/<name>/
├── README.md          ← entry point: quick start, modes, link to docs/
├── *.sh               ← shell scripts (portable, bash 4+)
└── docs/              ← detailed documentation (setup, lifecycle, reference, rubric)
    ├── README.md
    ├── SETUP.md
    ├── LIFECYCLE-GUIDE.md
    ├── USER-GUIDE.md
    ├── REFERENCE.md
    └── RUBRIC-GUIDE.md
```

## Benchmark

Validates and compares Claude Code skills using a scored rubric. Runs a skill definition against three standardised test briefs, scores outputs across seven dimensions (max 63 points), and produces a `decision.md` with a threshold-based verdict.

**Scripts:** `run-benchmark.sh`, `run-variance.sh`
**Documentation:** [scripts/benchmark/README.md](scripts/benchmark/README.md)

### Modes at a Glance

| Mode | Use when |
|------|----------|
| Baseline | New skill — does it improve on the unguided model? |
| Git main comparison | Revised skill on a branch — compare against the last committed version |
| Champion vs. Challenger | Compare any two explicit skill files |

### Verdicts at a Glance

| Verdict | Meaning |
|---------|---------|
| `PROMOTE` | Skill clears the threshold above the unguided baseline |
| `NO VALUE` | No measurable improvement over the unguided model |
| `REJECT` | Unguided model outperforms the skill |
| `SWITCH RECOMMENDED` | Challenger meaningfully beats the current version |
| `NO CHANGE` | Delta below threshold — insufficient evidence to switch |
| `CHAMPION CONFIRMED` | Current version outperforms the challenger |

For full documentation — setup, lifecycle, flags, scoring, and rubric customisation — see [docs/scripts/benchmark/](scripts/benchmark/).

## Agent Delegation

Installs the companion `agent-delegation` rule (`rules/agent-delegation.md`) into a target Claude Code project, along with the `UserPromptSubmit` hook that makes the delegation matrix consulted reliably. Without the hook, the rule is passive context — the hook fires deterministically when the user's prompt matches bulk-work keywords and injects a one-line reminder before the agent picks its first tool.

**Scripts:** `install.sh`
**Documentation:** [scripts/agent-delegation/README.md](../scripts/agent-delegation/README.md)
**Companion rule:** [docs/rules/agent-delegation.md](rules/agent-delegation.md)

### Effects on the Target

| Path | Result |
|------|--------|
| `<target>/.claude/rules/agent-delegation.md` | Copied (added \| updated \| unchanged) |
| `<target>/.claude/settings.json` | Hook merged (added \| already installed); existing keys preserved; created with `{}` if missing |

The installer is idempotent — re-running does not duplicate the hook. Idempotency is keyed off the marker `# agent-delegation-hook v1` on the first line of the hook command. Bump the marker (`v1` → `v2`) in `install.sh` to force a re-install when changing keywords or reminder text.

## Defensive Protocol v2

Installs the Defensive Protocol v2 rules (`rules/defensive-protocol-v2-{anti-slop,epistemology,session-management,over-engineering}.md`) into a target project **along with the hooks that enforce them**. The rules alone are self-applied behavioral guidance; the hooks make the high-risk guardrails deterministic — they fire before the agent acts, regardless of whether the rule text was consulted.

**Scripts:** `install.sh`, `test.sh`, `eval/run-trials.sh`, `eval/score-transcript.sh`
**Documentation:** [scripts/defensive-protocol/README.md](../scripts/defensive-protocol/README.md)
**Companion rules:** [docs/rules/defensive-protocol-v2-anti-slop.md](rules/defensive-protocol-v2-anti-slop.md), [epistemology](rules/defensive-protocol-v2-epistemology.md), [session-management](rules/defensive-protocol-v2-session-management.md), [over-engineering](rules/defensive-protocol-v2-over-engineering.md)

### Effects on the Target

| Path | Result |
|------|--------|
| `<target>/.claude/rules/defensive-protocol-v2-*.md` | Four rule files copied (added \| updated \| unchanged \| modified: kept) |
| `<target>/scripts/defensive-protocol/hooks/` | Six hook scripts and `lib/cmdparse.py` copied (plus the `--with` optional hooks) |
| `<target>/.claude/settings.json` | Hook entries merged; existing keys preserved; created with `{}` if missing |
| `<target>/.claude/settings.local.json` | Deny baseline merged into `permissions.deny`: `core` by default, `--deny core,iac`, `--deny none`; `--deny-target shared` writes `settings.json`. `Edit(<glob>)` and `Edit(<glob>/**)` denies are generated from `hardBlock.protectedPaths` (`Edit` rules cover every file-editing tool; `x` and `/x` are project-rooted, `//x` absolute — the same anchoring the hook uses); a generated rule the config no longer produces is reported, not deleted. Shadowed allows are reported; a removed deny is not re-added without `--force` |
| `<target>/CLAUDE.md` | Active-Rules sentinel block appended (created if missing) |
| `<target>/agents/{investigations,memory}/` | State directories created |

### Hooks Installed

| Hook | Event / Matcher | Behavior |
|------|-----------------|----------|
| `chmod-block.sh` | `PreToolUse` / `Bash` | Hard-block (`exit 2`) on `chmod +x` and exec-bit modes |
| `hard-block.sh` | `PreToolUse` / `Bash`, `Edit\|Write\|NotebookEdit` | Hard-block (`exit 2`) on local IaC mutation, force-push and `codex review --uncommitted` in any argument order; with `hardBlock` config, deploy wrappers and mutation of protected paths. Fails closed. Fixture suite: `tests/hard-block.bats` (case table `tests/fixtures/hard-block-cases.tsv`). Scope: `docs/templates/control-matrix.md` |
| `high-risk-gate.sh` | `PreToolUse` / `Bash` | `permissionDecision: ask` on `rm` recursive + force, force/delete push or a computed push argument, `reset --hard`, `rebase`, `branch -D`, `commit --amend`, `DROP`, `migrate`, bare `codex exec`; every segment of the command is judged |
| `pre-write.sh` | `PreToolUse` / `Edit\|Write\|mcp__.*` | Advisory overwrite/delete reminder (does not block) |
| `failure-reminder.sh` | `PostToolUseFailure` | Two-tier `FAILED/THEORY/PROPOSE` reminder |
| `over-engineering-reminder.sh` | `UserPromptSubmit` / `*` | Injects the 3-clause discriminator reminder on build/implement intent keywords (`implement`, `build`, `develop`, `add a`, `write a`); reminds only, does not detect |

Optional, installed with `--with`: `aws-session-check.sh` (`SessionStart`) prints the SSO token expiry of the active profile from local files only and always exits 0 (see `rules/environment-preflight.md`); `plan-doc-guard.sh` (`PreToolUse` / `Write`) denies a full-file `Write` to an existing plan document (see `rules/plan-document-writes.md`).

`failure-reminder.sh` truncates the echoed error to 15 lines / 800 characters. `hard-block.sh` and `high-risk-gate.sh` share the parser `hooks/lib/cmdparse.py` (python3 standard library).

The installer is idempotent — re-running produces an empty diff (verified by `tests/installer-common.bats` and `tests/installer-over-engineering.bats`). Hook merges are keyed off versioned markers (`# dp2-chmod-block v2`, etc.) checked in both `settings.json` and `settings.local.json`; hook commands are anchored at `$CLAUDE_PROJECT_DIR`, and a reinstall replaces older relative-path entries. Locally edited rules and hooks are kept (`<file>.upstream`, exit 3; see [OVERLAYS.md](OVERLAYS.md)). The CLAUDE.md block is keyed off the `<!-- BEGIN DEFENSIVE-PROTOCOL-V2 -->` sentinel.

Requires `jq` and `python3` (installer + hooks) and, for the test suite, `bats-core`. Verify an install with `bash scripts/defensive-protocol/test.sh`.

## Claude Toolkit

Installs battle-tested Claude Code session helpers — extracted from a production GitOps repository after weeks of live use — into a target project: a file-based commit helper that can never break on quoting, a hardened Codex review wrapper with machine-readable verdicts, post-squash-merge branch syncing, quiet command execution, a gated-workflow state digest, and a self-test harness. Two node hooks make the commit and markdown hygiene deterministic.

It also installs the **gated project skill suite** (`/project`, `/build`, `/define`, `/design`, `/milestone`, `/plan-feature`, `/spike`), flattening the library's authoring nesting into the layout Claude Code can actually discover. The suite and the scripts ship together because `/build` invokes `gcommit` by path. Use `--no-skills` to skip the skills (scripts, hooks and agents are still installed) and `--no-agents` to skip the agents.

**Scripts:** `install.sh`, `gcommit`, `branch-sync.sh`, `codex-review.sh`, `run-quiet.sh`, `state-status.sh`, `check.sh`, `verify-claude-md.sh`, `drift.sh` (library only, not installed)

`verify-claude-md.sh` is the CLAUDE.md decay gate: size, volatile identifiers, stale strings, required lines, referenced paths, installer sentinel pairs, and every rule opened by "Never" citing `(deny: <rule>)` that exists in a loaded settings file. Configure it in `toolkit.config.json` → `claudeMdGate`; run it as a CLI, or install it as a PostToolUse hook with `--with claude-md-gate` (it then judges only the project-root CLAUDE.md and exits 2 on failure so the model can correct the file). Templates: [docs/templates/](templates/README.md).

`bash scripts/claude-toolkit/drift.sh <workspace>` reports, read-only, how a consumer's installed toolkit files compare with the library: current, stale (naming the matching older commit), locally modified, accepted-local, or unknown (the workspace's own files, informational). It also flags a `SKILL.md` nested more than one level below `.claude/skills/`, backup rules (`*.original.md`, `*.bak.md`) that still load, and skills whose frontmatter `name` differs from the directory. Exit 1 when anything is stale, modified or flagged. `check.sh --drift <workspace>` runs it as one check.

`codex-review.sh --diff` sends untracked files only with `--include-untracked`; mark a change's new files with `git add -N` to review them without sending anything else.
Terraform providers cannot load inside the Codex read-only sandbox (it denies the unix sockets provider plugins need), so Codex cannot run `terraform validate` itself: run `validate` or `plan` first and attach the output with `--context-file`.
**Documentation:** [scripts/claude-toolkit/REFERENCE.md](scripts/claude-toolkit/REFERENCE.md) · bundle entry point: `scripts/claude-toolkit/README.md`

### Effects on the Target Repository

| Path | Result |
|------|--------|
| `<target>/.claude/scripts/*` | Seven scripts copied (added \| updated \| unchanged \| modified: a local edit is kept, `<file>.upstream` written, exit 3) |
| `<target>/.claude/hooks/*.js` | Two node hooks copied |
| `<target>/.claude/skills/{project,build,define,design,milestone,plan-feature,spike}/` | Gated project suite, **flattened** from the library's `skills/project/<sub>/` nesting so each is discoverable one level deep. Overlay copy — consumer-added files survive, nothing is deleted. Skip with `--no-skills` |
| `<target>/.claude/skills/{architecture-doc,research}/` | Installed beside `design/`, which `architecture-doc` reads; `narrative/` too with `--with narrative-hook` |
| `<target>/.claude/agents/*.md` | The subagents from `subagents/` ([AGENTS.md](AGENTS.md)); `agents.<name>` frontmatter overrides applied; skip with `--no-agents` |
| `<target>/.claude/settings.json` | Two hook entries merged (versioned markers, timeout + statusMessage); existing keys preserved; pre-existing **unmarked** entries invoking the same hook scripts are migrated, not duplicated |
| `<target>/.claude/.toolkit-manifest.json` | Install manifest: per-file source, hashes and library commit; drives local-edit protection ([OVERLAYS.md](OVERLAYS.md)) |
| `<target>/.claude/toolkit.config.json` | Project config, created from the template only if absent |
| `<target>/CLAUDE.md` | `CLAUDE-TOOLKIT` sentinel block appended (Git/commit + review guidance); created if missing; malformed sentinel pairs fail the install |
| `<target>/.cc-base-branch` | Only with `--base-branch NAME`, only if absent — never overwritten |

### Hooks Installed

| Hook | Event / Matcher | Behavior |
|------|-----------------|----------|
| `block-heredoc-commit.js` | `PreToolUse` / `Bash` | Denies `git commit` using a heredoc or multi-line `-m`; steers to `gcommit` / `git commit -F`. Optional (`commitHook.blockAuthorship`): denies Claude authorship lines in commit messages, `gcommit` files, `gh pr`/`gh issue`/`gh api` text and the files they name; editor-composed and `--template` messages are not inspected |
| `lint-md-on-edit.js` | `PostToolUse` / `Edit\|Write` | Auto-fixes edited `.md` files via `markdownlint-cli2` (silent no-op when the binary is absent) |
| `narrative-on-session-end.sh` (optional, `--with narrative-hook`) | `SessionEnd` | Forks the ending session in the background to file a session narrative into `DailyReports/narratives/`, gated on a real prompt and `narrativeHook.minToolUses` tool calls; narrow allowlist (read-only git through `narrative-git.sh`); logs in `${XDG_STATE_HOME:-~/.local/state}/claude-narrative-hook/` |
| `verify-claude-md.sh --hook` (optional, `--with claude-md-gate`) | `PostToolUse` / `Edit\|Write` | Runs the CLAUDE.md decay gate when the project-root CLAUDE.md is edited; exit 2 shows failures to the model |

The installer is idempotent — re-running produces an empty diff (verified by `tests/installer-claude-toolkit.bats` and `tests/installer-common.bats`). Hook merges are keyed off versioned markers (`# cc-toolkit-heredoc-block v1`, `# cc-toolkit-lint-md v1`), checked in both `settings.json` and `settings.local.json`; the CLAUDE.md block is keyed off the `<!-- BEGIN CLAUDE-TOOLKIT -->` sentinel.

Requires `jq` and `node` (hard); `markdownlint-cli2`, `codex` CLI, and GNU `timeout` are optional runtime dependencies (warn-only). Self-test with `bash scripts/claude-toolkit/check.sh`.

## Providers

`scripts/providers/check-models.sh --account <id> --profile <name> [--regions r1,r2] [--prefix P] [--fallback-profile N] [--list-only]` asserts the account, lists the active Bedrock inference profiles per region, probes each with a 1-token request under the identity Claude Code uses (listed is not entitled), and prints the models to pin. Tests: `tests/check-models.bats` (fake `aws` via `AWS_CLI`). The dual-provider pattern it serves: [PROVIDERS.md](PROVIDERS.md).
