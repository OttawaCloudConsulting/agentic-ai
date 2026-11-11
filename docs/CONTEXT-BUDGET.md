# Context budget

Always-loaded context — `CLAUDE.md`, every `.claude/rules/*.md` without a `paths:` filter, skill and agent descriptions — is paid for on every turn of every session.
Treat it as a budget: measure it, and put each piece of guidance where it costs least for the job it does.

## Where guidance belongs

| If it must... | Put it in | Why |
|---|---|---|
| fire without anyone remembering it | a **hook** | A hook runs deterministically and costs nothing until it fires; prose only works when the model happens to recall it |
| run as a repeated sequence of steps | a **skill** (or command) | Only its one-line description is always loaded; the body loads when invoked |
| shape judgement on every task | a **rule** | Standing constraints are the one thing that must be in context all the time |
| be enforced | a **deny** and/or a blocking hook, with the prose citing it | Prose alone is advisory; see [templates/control-matrix.md](templates/control-matrix.md) |

A rule that restates what a hook already enforces, or that walks through a procedure step by step, is paying always-loaded cost for something a cheaper mechanism does better.

## What costs most

In order:

1. **Output tokens** — the most expensive per token.
   Concise output styles and terse status lines save more than any prelude trimming.
2. **Per-turn injection** — hook output and reminders added on every prompt or tool call.
   Truncate what a hook echoes (`failure-reminder.sh` caps an error at about 15 lines / 800 characters).
3. **The always-loaded prelude** — cheapest per token after the first turn, because cached reads are priced low, but it is paid in every session.

## Measure before assuming

- Run `/context` before and after a change: an override that looks right can do nothing.
- `skillOverrides` with `"off"` removed user-level skill descriptions from context in one field measurement (about 9.7k to 8.0k tokens), but entries for plugin skills had no effect and were reverted.
- A file in `.claude/rules/` loads whatever its name: renaming a rule to `*.original.md` does not disable it.
  `bash scripts/claude-toolkit/drift.sh <workspace>` flags such backups.

## Patterns that worked

- **One decision, one encoding.** The delegation rule shrank from about 12 KB to about 4 KB by collapsing a trigger card, a matrix, a phrase-routing table and an escalation list — the same routing decision written four ways — into one routing table ([rules/agent-delegation.md](../rules/agent-delegation.md)).
- **Installer prose in docs, not rules.** Setup and installation text moves to `docs/`; the rule keeps only what shapes behaviour.
- **One layer per tool block.** Usage instructions for an external tool live in the user's `~/.claude/CLAUDE.md` or the project's, never both.
  An installer's CLAUDE.md block can be opted out of by emptying its sentinel pair ([templates/README.md](templates/README.md)).
- **A size gate on CLAUDE.md.** `scripts/claude-toolkit/verify-claude-md.sh` fails above `claudeMdGate.maxBytes` (default 10240); one workspace went from about 28 KB to about 8 KB under it.
- **Persona and motivation text removed** from rules, keeping the operative criteria.

## Effort and output style

- `outputStyle` set to a concise style, and per-model `modelSettings.effortLevel`, were used in the field workspaces this toolkit was measured in.
- Lowering the global effort level was considered and rejected; raising or lowering it per session with `/effort` kept quality where it mattered.
- Subagents carry their own `model` and `effort` in frontmatter ([AGENTS.md](AGENTS.md)), so bulk work runs at the level it needs without changing the session's.
