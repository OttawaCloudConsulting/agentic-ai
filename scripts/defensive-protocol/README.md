# Defensive Protocol v2 — Enforcement Layer

Installs the Defensive Protocol v2 rule trio **and** the Claude Code hooks that enforce it into a
target project. The rules alone are self-applied behavioral guidance; the hooks make the
high-risk guardrails deterministic — `chmod +x` is hard-blocked, destructive Bash commands pause
for confirmation, native-tool overwrites get an advisory reminder, and tool failures inject a
STOP/FAILED reminder.

## Quick Start

```bash
bash scripts/defensive-protocol/install.sh [--accept-local|--force] <target-repo-path>
```

Restart Claude Code in the target repo afterwards so the rules and hooks load.

## Prerequisites

`jq` and `python3` — required by the installer and the hook scripts (`hard-block.sh` and
`high-risk-gate.sh` parse commands with `hooks/lib/cmdparse.py`). The installer hard-fails loudly if
either is absent (Design Decision #15). `bats-core` is required only to run the test suite.

**Behaviour change:** the installer now registers `hard-block.sh`, which blocks local
`terraform`/`terragrunt`/`tofu` `apply`, `destroy`, `import` and state surgery, and git force-push,
from the first session (set `.claude/toolkit.config.json` → `hardBlock.iacBinaries` to `[]` to turn
the IaC rule off). It also merges the `core` deny set by default
(`scripts/defensive-protocol/settings/deny-baseline.json`): force-push, `codex review
--uncommitted`, executable-bit `chmod`, bulk staging and `git commit -a` are denied. Pass
`--deny none` to opt out. A deny you remove later is not re-added on reinstall unless `--force`.
Allow entries that a deny shadows are reported, because deny always wins.

```bash
brew install jq          # macOS
sudo apt-get install jq  # Debian/Ubuntu
```

## What It Installs

| Path in target | Result |
|---|---|
| `.claude/rules/defensive-protocol-v2-{anti-slop,epistemology,session-management,over-engineering}.md` | Four rules copied (added \| updated \| unchanged \| modified: kept) |
| `scripts/defensive-protocol/hooks/*.sh`, `hooks/lib/cmdparse.py` | Six hook scripts and the shared command parser (plus `plan-doc-guard.sh` / `aws-session-check.sh` with `--with`) |
| `.claude/settings.json` | Hook entries merged via `jq` (existing keys preserved; created as `{}` if missing) |
| `.claude/settings.local.json` | Deny baseline merged into `permissions.deny` (default `core`; `--deny core,iac`, `--deny none`; `--deny-target shared` writes `settings.json` instead) |
| `CLAUDE.md` | Active-Rules sentinel block appended (created if missing) |
| `agents/investigations/`, `agents/memory/` | State directories created |

## Hooks

| Hook | Event / Matcher | Behavior |
|---|---|---|
| `chmod-block.sh` | `PreToolUse` / `Bash` | **Hard-block (`exit 2`)** on `chmod +x`, `u+x`, `+rx`, numeric exec bits, and symbolic assignment modes that set exec (e.g. `u=rwx`, `a=rx`). Redirects to `bash script.sh`. |
| `hard-block.sh` | `PreToolUse` / `Bash` and `Edit\|Write\|NotebookEdit` | **Hard-block (`exit 2`)** on local IaC mutation (`terraform`/`terragrunt`/`tofu` `apply`, `destroy`, `import`, `taint`, `untaint`, `refresh`, `force-unlock`, mutating `state`/`workspace` verbs), git force-push in any argument order, and `codex review --uncommitted`. With `.claude/toolkit.config.json` → `hardBlock`: deploy wrapper scripts and any mutation of protected paths (only read-only commands may touch them). Fails closed. Scope and accepted gaps: [docs/templates/control-matrix.md](../../docs/templates/control-matrix.md). |
| `high-risk-gate.sh` | `PreToolUse` / `Bash` | **`permissionDecision: ask`** on `rm` recursive + force, `git push --force`/`-f`/`--delete`/`+refspec`/`:refspec` or a computed argument, `git reset --hard`, `git rebase`, `git branch -D`, `git commit --amend`, `DROP` (case-insensitive), `migrate`, bare `codex exec`. Judged on every segment (`;`, `&&`, newlines, `bash -c`, git `-C`). Fails closed (asks) on empty or unparseable input. |
| `plan-doc-guard.sh` (optional, `--with plan-doc-guard`) | `PreToolUse` / `Write` | Denies a full-file `Write` to an existing plan document (`planDocGuard.basenames`, default `progress.txt`, `prd.md`, `ARCHITECTURE_AND_DESIGN.md`), steering to `Edit`. |
| `aws-session-check.sh` (optional, `--with aws-session-check`) | `SessionStart` | Prints the SSO token expiry of the active profile (`AWS_PROFILE` → its `sso_session` or `sso_start_url` cache file). Local files only; always exits 0. |
| `pre-write.sh` | `PreToolUse` / `Edit\|Write\|mcp__.*` | Advisory overwrite/delete reminder (`additionalContext`). Does not block. |
| `failure-reminder.sh` | `PostToolUseFailure` | Two-tier reminder: STOP one-liner for short errors, full `FAILED/THEORY/PROPOSE` template for substantive ones (≥80 chars). |

## Idempotency

Re-running the installer produces no changes — verified by `tests/installer-*.bats`. Hook merges are
keyed off versioned markers (`# dp2-chmod-block v2`, etc.) on the first line of each hook command,
checked in both `settings.json` and `settings.local.json`; the CLAUDE.md block is keyed off the
`<!-- BEGIN DEFENSIVE-PROTOCOL-V2 -->` sentinel. Bump a marker suffix in `install.sh` to force
re-installation after changing hook behavior.

Hook commands are anchored at the project root —
`bash "$CLAUDE_PROJECT_DIR/scripts/defensive-protocol/hooks/<hook>.sh"` — so they keep working when
the Bash cwd changes. A reinstall replaces any older entry for the same hook script (a `v1`
relative-path entry, or a hand-wired absolute path) in the settings file where it lives.

## Upgrades never overwrite local edits

Rules and hook scripts are recorded in `.claude/.toolkit-manifest.json`. A file you edited since it
was installed is kept on a reinstall: the upstream version is written beside it as
`<file>.upstream` and the installer exits **3**. Re-run with `--accept-local` to keep your versions
or `--force` to take upstream. See [docs/OVERLAYS.md](../../docs/OVERLAYS.md).

## Testing

```bash
# Tier 1 — mechanical (bats hook tests + installer tests + rule-sync diff)
bash scripts/defensive-protocol/test.sh

# Tier 2 — behavioral eval (headless `claude -p`, ≥20 trials/scenario; run on demand — costs sessions)
bash scripts/defensive-protocol/eval/run-trials.sh [--trials N]
```

Tier 1 requires `bats-core` and `jq`. Tier 2 additionally requires the `claude` CLI and `git`, and
writes its report to `agents/investigations/eval-results.md`.

## Bundle Contents

```
scripts/defensive-protocol/
├── README.md            ← this file
├── install.sh           ← idempotent installer (F4.1)
├── test.sh              ← Tier 1 mechanical test entry point (F6.1)
├── hooks/
│   ├── chmod-block.sh
│   ├── high-risk-gate.sh
│   ├── pre-write.sh
│   └── failure-reminder.sh
└── eval/                ← Tier 2 behavioral eval harness (F6.1)
    ├── run-trials.sh
    └── score-transcript.sh
```

## Script Safety

Every script in this bundle is invoked with an explicit interpreter (`bash script.sh`) and never
carries the executable bit (Design Decision #19). The `chmod-block.sh` hook enforces this for the
whole target project.

## See Also

- Rule descriptions: [`docs/rules/defensive-protocol-v2-anti-slop.md`](../../docs/rules/defensive-protocol-v2-anti-slop.md), [`epistemology`](../../docs/rules/defensive-protocol-v2-epistemology.md), [`session-management`](../../docs/rules/defensive-protocol-v2-session-management.md)
- Design spec: [`docs/ARCHITECTURE_AND_DESIGN.md`](../../docs/ARCHITECTURE_AND_DESIGN.md)
- Scripts index: [`docs/SCRIPTS.md`](../../docs/SCRIPTS.md)
