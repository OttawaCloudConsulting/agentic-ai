# Claude Code Toolkit

Battle-tested helper scripts and tool hooks for Claude Code sessions: file-based
commits that can never break on quoting, a hardened Codex review wrapper, quiet
command execution, gated-workflow state digests, and deterministic markdown
hygiene. Extracted from a production GitOps repository after several weeks of
live use.

## Quick start

```bash
bash scripts/claude-toolkit/install.sh <target-repo-path>

# optionally run the CLAUDE.md decay gate after every CLAUDE.md edit:
bash scripts/claude-toolkit/install.sh --with claude-md-gate <target-repo-path>

# optionally pin the integration base branch for branch-sync.sh:
bash scripts/claude-toolkit/install.sh --base-branch develop <target-repo-path>
```

Restart Claude Code in the target repo afterwards.

### Scope

Installs **scripts, hooks, and the gated project skill suite**. Commands and rules are not installed
— copy those with `cp` (see [docs/COMMANDS.md](../../docs/COMMANDS.md#consuming-commands) and
[docs/RULES.md](../../docs/RULES.md)). Pass `--no-skills` to skip the skills (scripts, hooks and agents still install) and `--no-agents` to skip the agents.

Installing the suite here is deliberate: `/build` invokes `gcommit` and `/start-feature-auto`
invokes `codex-review.sh` by path, so shipping the skills alongside the scripts they call keeps the
pair consistent.

| Consumer | Requires | Effect if missing |
|---|---|---|
| `/build` | `gcommit` | Commit step fails on a missing script |
| `/start-feature-auto` (copy the command separately) | `codex-review.sh` | Review records as skipped; feature still closes |

### Skill layout: the suite is flattened

The library nests the suite as `skills/project/<sub>/` for authoring, but Claude Code scans
`.claude/skills/` **one level deep** and derives each slash command from the **directory name**. The
installer therefore flattens:

```
skills/project/SKILL.md + references/   ->  .claude/skills/project/     -> /project
skills/project/build/                   ->  .claude/skills/build/       -> /build
skills/project/define/                  ->  .claude/skills/define/      -> /define
        (design, milestone, plan-feature, spike likewise)
```

A wholesale `cp -r skills/project/ <target>/.claude/skills/project/` would leave all six sub-skills
one level too deep to be discovered, while `/project` routes to them by bare name — the workflow
would dead-end at the first gate.

Skill copies are an **overlay**: files you add inside an installed skill directory survive an
upgrade, and nothing is deleted. A stale file from an older version is not pruned — remove the skill
directory by hand for a clean reinstall.

### Upgrades never overwrite local edits

The installer records every file it writes in `.claude/.toolkit-manifest.json`. On a reinstall, a
file you edited since it was installed is **kept**: the new upstream version is written beside it as
`<file>.upstream`, the file is listed under `LOCALLY MODIFIED`, and the installer exits **3**.
Re-run with `--accept-local` to keep your versions (later upgrades keep them too) or `--force` to
take the upstream versions. Project values belong in `.claude/toolkit.config.json` (created once,
never overwritten) and `.claude/overlays/`; see [docs/OVERLAYS.md](../../docs/OVERLAYS.md).

Run the installer from a full checkout of the library: it sources `scripts/lib/install-common.sh`,
so a copy of this directory taken on its own refuses to install.

## What gets installed

| Item | Destination | Effect |
|---|---|---|
| `gcommit` | `.claude/scripts/` | Commit via message file (`git commit -F`) — quoting can never break |
| `branch-sync.sh` | `.claude/scripts/` | Reset a feature branch onto the integration base after a squash-merge |
| `codex-review.sh` | `.claude/scripts/` | Hardened Codex review wrapper: closed stdin, timeout, read-only sandbox, `VERDICT: PASS/FAIL` |
| `run-quiet.sh` | `.claude/scripts/` | Run any command, log fully to `$TMPDIR`, print only a summary |
| `state-status.sh` | `.claude/scripts/` | ~15-line digest of gated-workflow state files + `--check-buildable` gate |
| `check.sh` | `.claude/scripts/` | Self-test harness for every script and hook in this toolkit |
| `hooks/block-heredoc-commit.js` | `.claude/hooks/` | PreToolUse/Bash — denies `git commit` with heredoc or multi-line `-m`, steers to gcommit. With `toolkit.config.json` → `commitHook.blockAuthorship: true` it also denies Claude authorship lines in commit messages and PR text (command text, `-F`/`--file`/`--body-file`/`--input` files, `gh api` body fields, a `gcommit` file argument; read under the cwd and every `cd`/`-C` target). Editor-composed and `--template` messages are not inspected; the `attribution` / `includeCoAuthoredBy` settings complement it |
| `hooks/lint-md-on-edit.js` | `.claude/hooks/` | PostToolUse/Edit\|Write — auto-fixes edited markdown via `markdownlint-cli2` |
| Hook wiring | `.claude/settings.json` | jq-merged, versioned markers (`# cc-toolkit-heredoc-block v1`, `# cc-toolkit-lint-md v1`); idempotent across `settings.json` and `settings.local.json`; migrates pre-existing unmarked entries in the file where they live |
| Install manifest | `.claude/.toolkit-manifest.json` | Per-file source, hashes and library commit; drives local-edit protection |
| Project config | `.claude/toolkit.config.json` | Created from the template only if absent; never overwritten |
| Guidance block | `CLAUDE.md` | Sentinel-guarded (`<!-- BEGIN CLAUDE-TOOLKIT -->`) Git/commit + review rules |
| `.cc-base-branch` | repo root | Only with `--base-branch`, only if the file is absent — never overwritten |

Everything is invoked with `bash <script>`; the installer never sets an
executable bit.

## Script reference

| Script | Invocation | Notes |
|---|---|---|
| gcommit | `bash .claude/scripts/gcommit "subject"` or pipe a full message on stdin | Also accepts a message-file path as the argument |
| branch-sync.sh | `bash .claude/scripts/branch-sync.sh [feature-branch]` | Base branch: `$CC_BASE_BRANCH` → `.cc-base-branch` → origin HEAD. Interactive confirm; refuses a dirty tree |
| codex-review.sh | `bash .claude/scripts/codex-review.sh [-C DIR] [--code\|--docs] [--context-file F] --diff \| --staged \| --commits A..B \| FILE...` | Exit 0 = PASS, 1 = FAIL, **2 = no verdict (timeout/error) — never treat as PASS**. `--diff` withholds untracked files unless `--include-untracked`. Stdout is P1/P2 (or D1/D2) lines, `SUMMARY … full=<file>` (caller deletes it) and `VERDICT`. Default timeout 900s (`-t` / `$CODEX_REVIEW_TIMEOUT`); run in the background. Offline tests: `bash scripts/claude-toolkit/tests/codex-review-test.sh` |
| run-quiet.sh | `bash .claude/scripts/run-quiet.sh <cmd> [args...]` | Preserves the command's exit code |
| state-status.sh | `bash .claude/scripts/state-status.sh [root]` / `--check-buildable SLUG [root]` | Layout override: `CC_MILESTONE_GLOB` |
| check.sh | `bash .claude/scripts/check.sh` (installed) / `bash scripts/claude-toolkit/check.sh [--drift <workspace>]` (library) | Runs syntax + fixture tests for the whole toolkit; `--drift` adds a drift report |
| verify-claude-md.sh | `bash .claude/scripts/verify-claude-md.sh [PATH]`; as a hook with `--with claude-md-gate` | CLAUDE.md decay gate: size, volatile identifiers, stale strings, required lines, referenced paths, every "Never" rule citing a deny that exists, installer sentinel pairs. Config: `toolkit.config.json` → `claudeMdGate`. Hook mode judges only the project-root CLAUDE.md (plus `claudeMdGate.files`) and exits 2 so the model sees a failure. Template: [docs/templates/](../../docs/templates/README.md) |
| drift.sh | `bash scripts/claude-toolkit/drift.sh [--quiet] <workspace>` (library only; not installed) | Read-only: current / stale / modified / accepted-local / unknown per installed file, plus nested-skill, backup-rule and name-mismatch flags. Exit 1 when anything is stale, modified or flagged |

## Dependencies

| Dependency | Needed by | Installer behavior |
|---|---|---|
| `jq` | installer, codex-review.sh, check.sh | **Hard prerequisite** |
| `node` | both hooks, check.sh | **Hard prerequisite** |
| `markdownlint-cli2` | lint-md-on-edit hook | Warn only — the hook calls the **bare binary** (no `npx` fallback, by design: a PostToolUse hook must be fast and silent). Absent = silent no-op |
| `codex` CLI | codex-review.sh | Warn only |
| GNU `timeout` / `gtimeout` | codex-review.sh | macOS: `brew install coreutils` |

## Consumer notes

- **Consumers with hand-written Git/commit guidance in `CLAUDE.md`** should
  dedupe it against the installed sentinel block — the installer appends, it
  does not replace hand-written sections.
- **`assets/eslint.config.mjs`** is not auto-installed. Copy it to the consumer
  repo root only if that repo's pre-commit runs `npx eslint` and the repo has no
  eslint config (the new `.claude/hooks/*.js` files would otherwise break the
  hook). It would clobber an existing eslint setup — hence manual.
- The skills/commands in this library reference these scripts at their installed
  paths (`bash .claude/scripts/...`), assuming the repo root as working
  directory.

## Self-test

```bash
bash scripts/claude-toolkit/check.sh     # bundle layout
bash .claude/scripts/check.sh            # installed layout
bats tests/installer-claude-toolkit.bats # installer behavior
```
