# Sub-agents

The toolkit ships Claude Code sub-agent definitions in `subagents/`.
Seven of them are workers for a single orchestrating command or skill, which runs in the main session; none of those is for standalone use.
The eighth, `over-engineering-reviewer`, is a standalone read-only reviewer.

## Inventory

| Agent | Model | Effort | Tools | Orchestrator |
| --- | --- | --- | --- | --- |
| `investigator` | opus | high | all except `Agent` | `commands/investigate.md` |
| `feature-planner` | sonnet | medium | `Read, Grep, Glob, Bash` | `commands/start-feature-auto.md` |
| `feature-implementer` | sonnet | medium | all except `Agent` | `commands/start-feature-auto.md` |
| `architecture-scanner` | sonnet | medium | all except `Agent, Write, Edit, NotebookEdit, WebFetch, WebSearch`; CLAUDE.md omitted | `skills/architecture-doc/SKILL.md` |
| `architecture-synthesizer` | opus | high | `Read, Glob, Grep` | `skills/architecture-doc/SKILL.md` |
| `research-analyst` | sonnet | high | `Read, Glob, Grep, Bash, Write, WebFetch, WebSearch`, Context7 | `skills/research/SKILL.md` |
| `research-redteam` | opus | high | same as `research-analyst` | `skills/research/SKILL.md` |
| `over-engineering-reviewer` | sonnet (override with `agents.over-engineering-reviewer.model` for a non-author model) | not set (inherits the session's) | `Read, Grep, Glob` | none; spawned on demand by the main session |

`over-engineering-reviewer` was formerly in `agent-profiles/` and is now installed like the others.

## Installation

`scripts/claude-toolkit/install.sh` copies every `subagents/*.md` to `<target>/.claude/agents/`.
Each file is tracked in the install manifest (`<target>/.claude/.toolkit-manifest.json`), so local edits are preserved on upgrade the same way as for skills and scripts.
`--no-agents` skips the step.

Per-agent frontmatter overrides go in `<target>/.claude/toolkit.config.json` under `agents.<name>.<frontmatter-key>`, and the installer applies them to the installed copy:

```json
{
  "agents": {
    "feature-implementer": { "model": "opus" },
    "research-analyst": { "effort": "medium" }
  }
}
```

The source directory is `subagents/`, not `agents/`, because `agents/` is the defensive-protocol runtime state directory (investigations, handoffs) and is gitignored.

Agent definitions load at session start.
After installing or editing an agent, start a new session.

## Conventions

- Orchestrators spawn agents by `subagent_type` and do not pass `model`; frontmatter sets model and effort.
  The one exception: `/start-feature-auto` may re-spawn `feature-implementer` once with `model: "opus"` after two failures on the same scope.
- No agent can spawn another agent; all sequencing happens in the orchestrator.
- Agents cannot ask the user questions; every `AskUserQuestion` checkpoint is in the orchestrator.
- Every Codex call stays in the orchestrator; no agent runs Codex.
- Every orchestrated agent's final message starts with a `STATUS:` line that the orchestrator branches on.
  `over-engineering-reviewer` is the exception: it returns findings lines, or a single `FINDINGS: none` line.
- Agents load CLAUDE.md and `.claude/rules/` (except `architecture-scanner`), and settings hooks and permission deny rules apply inside them.

### permissionMode

No agent sets `permissionMode`.
`feature-implementer` writes files, but it inherits the session's permission mode, so a session running in `default` or `plan` mode is not silently escalated when the implementer is spawned.

### omitClaudeMd

`architecture-scanner` sets `omitClaudeMd: true`, so it scans the target without the project's CLAUDE.md in context.
The key requires Claude Code v2.1.271 or later.

## investigate

Orchestrator: defines the symptom, creates `agents/investigations/<slug>/<slug>.md` from the template, runs the environment preflight (`.claude/rules/environment-preflight*.md`) when a cloud environment is involved, runs both Codex reviews through `.claude/scripts/codex-review.sh`, performs approved state-changing actions, and closes the investigation.

### `investigator`

Inputs: `investigation_file`, `round` (`hypotheses` or `test`), `env_profile` / `env_account` when the preflight ran, `codex_findings`, `action_result`.

Writes only under `agents/investigations/<slug>/`.
Runs read-only tests with the project's read-only credentials; never edits source or configuration, deploys, runs an infrastructure plan or apply, writes to a cloud environment, commits, or switches branches.
When a test needs any of those, it returns `needs_action` instead.

- Round `hypotheses`: records Facts and 3+ Theories with tests, runs no tests, returns `hypotheses_ready`.
- Round `test`: triages Codex findings as VALID or REJECTED in the file, records `action_result`, tests one theory at a time, returns `needs_action`, `resolved` (Resolution filled, Status left `Active`), or `blocked`.

Return contract:

```
STATUS: hypotheses_ready | needs_action | resolved | blocked
SUMMARY: ...
IMPLICATED_FILES: ...
ACTION: ...      (needs_action)
EXPECT: ...      (needs_action)
BLOCKER: ...     (blocked)
```

Flow:

1. Spawn with `round: hypotheses`.
2. Orchestrator runs the Codex hypothesis review on the investigation file plus `IMPLICATED_FILES`.
3. Resume the same agent with `SendMessage` (`round: test`, `codex_findings`); if the agent id is gone, spawn a fresh `investigator` on the investigation file, which carries the full state.
4. `needs_action`: orchestrator presents `DOING` / `EXPECT` / `IF MISMATCH`, performs or declines the action, and resumes the agent with `action_result`.
5. `resolved`: orchestrator runs the Codex resolution review and resumes the agent to triage it; an unsupported root cause returns to testing.
6. Orchestrator confirms and applies the fix, sets Status `Resolved`, and reports.

## start-feature-auto

Orchestrator: selects the feature from `progress.txt`, reviews the plan, writes NOTES (including `BASE` per target repo and `STREAMS` for team runs), implements inline features itself, records `CODE COMPLETE` or `INCOMPLETE`, runs the Codex review, and closes the feature only when every gate has evidence; a user hand-off leaves it `[~]` with `AWAITING`. A resumed run continues after the last NOTES field written.
All `progress.txt` edits follow `.claude/rules/plan-document-writes.md`.

### `feature-planner`

Inputs: `feature`, `progress_path`, `prd_path`, `architecture_path` (or `absent`), `header_constraints` (the `progress.txt` header lines, verbatim).

Read-only; `Bash` is limited by its prompt to search and inspection commands.
Reads the feature's PRD section and relevant architecture sections, checks dependencies, scans the codebase, and recommends `inline`, `sub-agent`, or `team`.

Return contract:

```
STATUS: ready | blocked
SUMMARY / FILES IDENTIFIED / TARGET REPOS / KEY DECISIONS / DEPENDENCIES / BLOCKERS
ACCEPTANCE CRITERIA: numbered list
EXECUTION: <model> -- <rationale>
STREAMS: (team only)
CHECKS: commands to run
FORBIDDEN: commands the progress.txt header forbids
```

On resume at Step 6 or Step 7, the planner runs only to recover the acceptance criteria, `CHECKS` and `FORBIDDEN`; its output is not written to NOTES.

### `feature-implementer`

Inputs: `scope`, `files`, `requirements`, `acceptance_criteria`, `key_decisions`, `architecture_path`, `checks` (the planner's `CHECKS` and `FORBIDDEN`). For `team`, each stream gets the full contract scoped to that stream.

Spawned with `isolation: "worktree"`: one for `sub-agent`, one per stream in parallel for `team`.
Runs the `checks` it is given, or the tests and linters that exist for the touched code when there are none, and never a forbidden command.
In a worktree it commits its work as one commit on the worktree branch (never pushes); the orchestrator merges that branch and reviews `BASE..HEAD`.
Never edits `progress.txt`, `prd.md`, `spec.md`, or `docs/ARCHITECTURE_AND_DESIGN.md`; never runs an infrastructure `apply`, `destroy` or `import`, never mutates IaC state, and never pushes.

Return contract:

```
STATUS: complete | partial | failed
FILES CHANGED / WORKTREE (path, branch, commit) / CHECKS
ACCEPTANCE: | # | Criterion | Met | Evidence |
NOTES: ...
```

Any `no` in `ACCEPTANCE` keeps the feature `[~]`.

### Worktree limitation

A worktree contains only the session's repository, cut from its default branch.
The orchestrator therefore runs the feature `inline` when:

- a planner `TARGET REPOS` entry is a sibling repository rather than the session's repository,
- the session runs at a workspace root that is not itself a git repository, or
- the work depends on a named branch that is not merged into the default branch.

## architecture-doc

Orchestrator: resolves `target_path`, selects Create or Audit mode, probes MCP servers, verifies the spec and canonical files exist, writes `findings.md` and the output document, runs redaction and structural validation, embeds diagrams, runs the review loop, and cleans up.

Both agents read their instructions from the skill's reference files and receive inputs as `KEY: value` lines that fill the spec's `{{KEY}}` markers.
A missing key returns `STATUS: error reason=missing input <KEY>`.

| Agent | `spec_path` | Keys |
| --- | --- | --- |
| `architecture-scanner` | `references/scan-agent-prompt.md` | `HEURISTICS_PATH`, `TARGET_PATH`, `MCP_TOOLS_LIST`, `MONOREPO_ACKNOWLEDGED`, `SCRATCH_DIR` |
| `architecture-synthesizer` | `references/synthesis-agent-prompt.md` | `MODE` (`CREATE` / `AUDIT`), `TARGET_PATH`, `OUTPUT_DOC_PATH`, `FINDINGS_PATH`, `TEMPLATE_PATH`, `SCRATCH_DIR`, `AUDIT_RULES_PATH` (Audit only) |

`spec_path` is relative to the architecture-doc skill's directory. The orchestrator resolves every path once — the spec, the design skill's directory (`../design` when installed, `../project/design` in this repository), the template, the heuristics and the audit rules — and passes them as absolute paths; agents never resolve a path themselves.

`architecture-scanner`:

- Follows the block between `--- BEGIN PROMPT ---` and `--- END PROMPT ---`.
- Reads only inside `TARGET_PATH`; `spec_path` and `HEURISTICS_PATH` are exempt.
- Uses the absolute paths it is given; never resolves a path against its working directory.
- Limits `Bash` to `ls -R` and `git log --oneline -20`, and MCP to the tools in `MCP_TOOLS_LIST`.
- Returns findings inline between `--- BEGIN FINDINGS ---` / `--- END FINDINGS ---`.

`architecture-synthesizer` follows the `--- BEGIN CREATE ---` or `--- BEGIN AUDIT ---` block for its mode and returns the full document inline between `--- BEGIN DOCUMENT ---` / `--- END DOCUMENT ---`.

Canonical files (paths in this repository; the design sub-skill is flattened to `.claude/skills/design/` on install, which is why the orchestrator resolves the design directory itself):

- Template: `skills/project/design/assets/architecture-template.md`
- Scan heuristics: `skills/project/design/references/gate-2-design.md`
- Audit rules: `skills/architecture-doc/references/audit-mode.md`

## research

Orchestrator: resolves the question, inputs, tooling, and artifact path; confirms once; runs the two agents in sequence; assembles the artifact from `skills/research/references/artifact-format.md`; writes the Recommendation; handles follow-ups.

| Agent | `spec_path` | Inputs | Writes |
| --- | --- | --- | --- |
| `research-analyst` | `skills/research/references/research-agent.md` | `research_question`, `input_files`, `available_tooling`, `output_path` | `<tmp>/research-<slug>-findings.md` |
| `research-redteam` | `skills/research/references/redteam-agent.md` | `findings_path`, `input_files`, `research_question`, `available_tooling`, `output_path` | `<tmp>/research-<slug>-redteam.md` |

Each agent follows the spec's "Agent prompt" section, receives its inputs as `KEY: value` lines, and returns `STATUS: error reason=missing input <KEY>` when one is missing.
Both use the Context7 MCP tools where available and fall back to `WebFetch` and `WebSearch` otherwise.
Each agent writes only its `output_path`; the red-team agent never modifies the findings.
Final message: `STATUS: written <output_path>` or `STATUS: error reason=<description>`.
The two run sequentially: the red-team agent starts only after the findings file exists and contains `## Load-Bearing Claims`.

## Follow-on audit

These `general-purpose` mentions remain in `commands/` and `skills/`, outside `commands/investigate.md`, `commands/start-feature-auto.md`, `skills/architecture-doc/` and `skills/research/`, which are being converted separately.

| Location | Kind |
| --- | --- |
| `commands/compliance-auto-assess.md:25` | spawn (`subagent_type: "general-purpose"`) |
| `skills/workitems/SKILL.md:163` | spawn (one `general-purpose` sub-agent per milestone) |
| `skills/workitems/references/generation-plan.md:113` | spawn (`general-purpose` as the agent type) |
| `skills/occ-skill-creator/review/FEEDBACK.md:13` | prose only, not a spawn |
| `skills/occ-skill-creator/review/FEEDBACK.md:113` | prose only, not a spawn |
| `skills/occ-skill-creator/review/PLAN.md:118` | prose only, not a spawn |
| `skills/occ-skill-creator/review/PLAN.md:126` | prose only, not a spawn |
| `skills/red-team/CONCEPT.md:5` | prose only, not a spawn |

The three spawns are candidates for dedicated agent definitions; the prose mentions need no change.
