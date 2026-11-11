# Plan-Document Writes

**Source:** `rules/plan-document-writes.md`
**Activation:** Automatic — loaded when placed in `.claude/rules/`.

The active work item's cross-session plan files — `progress.txt`, `prd.md` / `spec.md`, the architecture document — are read immediately before editing, changed with a targeted `Edit` (never a full `Write`), and re-read afterwards.
When an orchestrator delegates, it owns every edit to these files.
Scoped-out concerns never enter them.
The optional `plan-doc-guard.sh` hook (`scripts/defensive-protocol/install.sh --with plan-doc-guard`) denies a full-file `Write` to an existing plan document; the basenames come from `.claude/toolkit.config.json` → `planDocGuard.basenames`.

Interaction with the shipped skills, when `plan-doc-guard.sh` is installed:

- `/create-prd`, the `/project` bootstrap and `/define` Gate 1 create `prd.md`, `progress.txt` and `docs/ARCHITECTURE_AND_DESIGN.md` with `Write`; creating a new file is allowed, and a re-run that would regenerate an existing one is denied — edit the existing file instead, or move it aside first.
- `/architecture-doc` Audit mode replaces an existing architecture document with a full `Write`; when the hook denies it, the skill leaves the updated document in its scratch directory (`docs/.architecture-doc/ARCHITECTURE_AND_DESIGN.audit.md`) and says so.

Motivated by a field incident in which a full-file write dropped uncommitted `progress.txt` content.
