# Plan-Document Write Discipline

> Files that carry state across sessions are edited, never rewritten.
> Extends the Native-Tool Writes section of `defensive-protocol-v2-anti-slop.md`.

## Scope

The active work item's plan documents — the files that carry feature status, requirements and design decisions between sessions:

- `progress.txt`
- `prd.md` (and `spec.md` where `/create-spec` is used)
- the architecture document (`docs/ARCHITECTURE_AND_DESIGN.md` or the work item's copy)

With the `/project` suite these live under `.project/<slug>/`; other layouts keep them per work item.
"The active work item's" copy is the one in scope, wherever it lives.

## Procedure

1. **Read immediately before editing.** Never edit from memory of an earlier read — another session or feature may have changed the file.
2. **Targeted `Edit`, never `Write`,** on an existing plan document. A full-file write silently drops whatever it did not reproduce. The optional `plan-doc-guard.sh` hook enforces this step.
3. **Re-read after editing.** Confirm no duplicated header, no lost section, and that the edit landed where intended.

## Ownership

When an orchestrator delegates to sub-agents, the orchestrator owns every edit to these files.
Agents return what changed; the orchestrator records it.

## Scoped-out concerns

A concern scoped out of the current work item does not enter these documents — not as a TODO, not as a note "for later".
Scope decisions belong in the conversation or the PRD's own out-of-scope section.
