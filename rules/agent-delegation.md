# Multi-Agent Delegation

> Delegate bulk discovery, repetitive generation, and repo-wide search to specialized
> sub-agents. The main thread (coordinator) keeps architectural ownership. State the
> delegation decision before the first tool call on any bulk task.

## Entry Condition

Before starting any task with more than five read-only tool calls, multi-file
enumeration, or repo-wide search, state which agent should run it — including "me".
This is a forcing function; the table below is only consulted reliably when it fires.

## Routing Table

| Agent | Delegate when (example trigger) | Strengths | Weaknesses |
|---|---|---|---|
| **main thread (me)** | Default: feature dev, refactor, debug, coordinated multi-file changes; "refactor this subsystem safely", "implement production-ready feature" | Holds architectural context; integrates delegated outputs | Consumes primary context window on bulk work |
| **Explore** | Bulk read-only discovery; "where is X defined", "enumerate files matching..." | Preserves main context; quick/medium/thorough breadth | Read-only; excerpts not whole files |
| **cavecrew-investigator** | Locate code; "find where X is defined...", map a directory | Caveman-compressed output (~60% fewer tokens back to main) | Refuses to suggest fixes; locate-only |
| **general-purpose** | Open-ended multi-step search; "scan the repository for...", "trace all usages of..." | Full toolset; persistent multi-step reasoning | Heavier than Explore; validate before merge |
| **Plan** | Architecture decisions; "design the architecture for..." | Step-by-step plans, critical files, trade-offs | Read-only; planning only |
| **cavecrew-builder** | 1-2 file surgical edit; "surgical edit / rename..." | Bounded edits; caveman diff receipt | Hard-refuses 3+ file scope; not for new features |
| **cavecrew-reviewer** | Diff/branch/PR review; "review this diff / PR..." | One line per finding, severity-tagged | Review only; skips formatting nits |
| **codex:codex-rescue** | Terminal/scripting, second opinion; "write a shell script to...", "second opinion / root-cause this..." | Independent engine; strong execution-oriented accuracy | External runtime; validate before merge |
| **Agent + `model: haiku`** | Cheap localized tasks; "generate exhaustive unit tests for...", "update docs / schema mappings..." | Fast, low-cost | Weak at deep architectural reasoning |
| **Agent + `model: opus`** | Unresolved failures, security design, hard debugging; "investigate unresolved multi-system failures..." | Maximum reasoning depth | Highest latency and cost |

**Toolkit agents** (installed to `.claude/agents/` by the claude-toolkit installer) are spawned by
the command that owns them, not routed to ad hoc: `investigator` (`/investigate`), `feature-planner`
and `feature-implementer` (`/start-feature-auto`), `architecture-scanner` and
`architecture-synthesizer` (`/architecture-doc`), `research-analyst` and `research-redteam`
(`/research`), `over-engineering-reviewer` (isolated over-engineering review). If one is missing,
reinstall rather than substituting `general-purpose`, which lacks the agent's tool limits.

**Plugin availability.** `cavecrew-*` agents come from the `caveman` plugin and
`codex:codex-rescue` from the `codex` plugin — neither ships with Claude Code. In a
harness without them, route those rows to the built-ins: `cavecrew-investigator` →
`Explore`, `cavecrew-builder` → `Agent + model: haiku` (or the main thread),
`cavecrew-reviewer` → `general-purpose`, `codex:codex-rescue` → `general-purpose`.
Check the available-agents list in your session before delegating to a plugin agent.

## Principles

- The coordinator keeps architectural ownership, `CLAUDE.md` conformance, and final
  integration even when subtasks are delegated.
- Delegate with explicit scope, constraints, and interfaces; request implementation-ready
  output; avoid open-ended rewrites without constraints.
- Every delegated output is reviewed for architectural consistency, validated against
  project conventions, and tested before merge — never merged unreviewed.
- Escalate to `Agent + model: opus` when blocked after multiple iterations, architectural
  uncertainty persists, or debugging turns non-deterministic. Escalation is intentional,
  not automatic.
- Do not delegate: small edits solvable within current context, highly coupled changes
  needing deep continuity, security-sensitive implementations without review, active
  merge-conflict areas, or tasks where delegation overhead exceeds implementation effort.
