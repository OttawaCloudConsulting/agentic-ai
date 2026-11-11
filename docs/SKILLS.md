# Skills Reference

Skills are portable bundles that provide structured workflows with supporting assets (scripts, references, templates). Each skill is a directory containing a `SKILL.md` definition plus supporting files. Most skills in this index are invoked with `/<skill-name>` in the Claude Code CLI. Codex-specific skill suites are listed separately in the same table and use their documented `$skill` explicit invocation names.

For single-file commands (no supporting assets), see [COMMANDS.md](COMMANDS.md).

## Quick Reference

| Skill | Command | Purpose | Details |
|---|---|---|---|
| CDK Testing | `/cdk-testing` | Validate, scan, build, test, and deploy CDK code | [View](skills/cdk-testing.md) |
| Terraform Testing | `/terraform-testing` | Validate, scan, plan, and deploy Terraform code | [View](skills/terraform-testing.md) |
| ITSG Assessment | `/itsg-assessment` | ITSG-33 / CCCS Medium compliance assessment for Canadian GC cloud workloads handling Protected B data; discovers infrastructure and application code, applies the full CCCS Medium profile, optional per-control evidence documents, user checkpoints | [View](skills/compliance-assess.md) |
| NIST FedRAMP Assessment | `/nist-fedramp-assessment` | NIST SP 800-53 Rev 5 / FedRAMP Moderate compliance assessment for US cloud workloads with dual inheritance model and FedRAMP ATO readiness | [View](skills/compliance-assess.md) |
| NIST CSF Assessment | `/nist-csf-assessment` | NIST CSF 2.0 outcome-based assessment across all 6 Functions with platform-agnostic evidence mapping, 800-53 informative references, and self-updating Phase 0 that always validates against the latest published CSF version | [View](skills/compliance-assess.md) |
| Create Spec | `/create-spec` | Capture requirements, scope, and interface contracts in a root-level `spec.md` before the PRD; seeds from a plan-mode plan when one exists | [View](skills/create-spec.md) |
| Create PRD | `/create-prd` | Guided interview to produce a PRD, architecture document, and progress file for a new project; runs confirmation-only when a `spec.md` exists | [View](skills/create-prd.md) |
| Define | `/define` | Single-session codebase assessment, optional Working Backwards, and PRD creation (Gates 0/WB/1) | [View](skills/define.md) |
| Design | `/design` | Architecture and design specification from approved PRD, with refresh mode for deviation consolidation (Gate 2) | [View](skills/design.md) |
| Milestone | `/milestone` | Per-milestone feature breakdown with acceptance criteria and revision support (Gate 3) | [View](skills/milestone.md) |
| Plan Feature | `/plan-feature` | Per-feature implementation plan with sub-feature sizing and test commands (Gate 4) | [View](skills/plan-feature.md) |
| Build | `/build` | Sub-feature implementation from Gate 4-approved plans with test gating and deviation tracking | [View](skills/build.md) |
| Spike | `/spike` | Adversarial technical research with red-team validation and follow-up support | [View](skills/spike.md) |
| Research | `/research` | Standalone adversarial technical research from free text and/or existing files, with independent red-team validation; no `/project` bootstrap or `progress.txt` | [View](skills/research.md) |
| Red-Team | `/red-team` | Adversarial review of any artifact — spawns parallel sub-agents with different adversarial lenses | [View](skills/red-team.md) |
| OCC Skill Creator | `/occ-skill-creator` | Guide for creating new skills that extend Claude's capabilities | [View](skills/occ-skill-creator.md) |
| OCC Skill Refactor | `/occ-skill-refactor` | Reviews and refactors an existing skill against quality standards and best practices | [View](skills/occ-skill-refactor.md) |
| Project Codex Skills | `$project` | Codex project suite -- bootstraps state, reports status, routes to the next explicit `$project-*` skill | [View](skills/project.md) |
| Rule Creator | `/rule-creator` | Interactive rule generation with documentation and catalog updates | [View](skills/rule-creator.md) |
| Over-Engineering Review | `/over-engineering-review` | On-demand 3-clause discriminator pass over a diff/file/plan; classifies findings safe-remove / needs-decision / keep / harmful-theater; composes `/simplify` and `/code-review` | [View](skills/over-engineering-review.md) |
| Narrative | `/narrative` | Write the argued prose record of a work session into `DailyReports/narratives/`, source for daily reports and status conversations | [View](skills/narrative.md) |
| Daily Report | `/daily-report` | Write the daily status report into `DailyReports/YYYYMMDD.txt` from session narratives, git commits, and project artifacts; defaults to today, reconstructs past dates on request | [View](skills/daily-report.md) |
| Close-Out | `/close-out` | End-of-change verification for an IaC change: preflight, fmt, validate, plan, worktree baseline, progress update, one-line VERIFIED/BLOCKED verdict; project commands from an overlay | [View](skills/close-out.md) |
| Verify Deploy | `/verify-deploy` | Prove a container deploy landed the pinned image (unpushed check, CI build after push, ECS digest vs pin, stopped tasks); DEPLOYED-VERIFIED/BLOCKED verdict; selectors from an overlay | [View](skills/verify-deploy.md) |
| Work Items | `/workitems` | Generate a linked Epic/Feature/Story work item document set from project artifacts, for Jira, Azure DevOps, or any tracker | [View](skills/workitems.md) |

## How Skills Work

- Skills live in `skills/<name>/` at the repository root (drop-in source)
- Consumers copy the entire directory to `.claude/skills/<name>/` in their target project
- Each skill directory contains:
  - `SKILL.md` — the skill definition with YAML frontmatter (`name`, `description`)
  - `scripts/` — executable shell scripts (optional)
  - `references/` — supporting documentation loaded on-demand (optional)
  - `assets/` — data files read by scripts, not loaded into context (optional)
- The `description` field in frontmatter includes trigger phrases so the model knows when to invoke the skill
- Skills are invoked manually via `/<skill-name>` or automatically when the model matches trigger phrases
- Set `disable-model-invocation: true` in frontmatter to prevent auto-triggering (use for interactive or destructive skills)

### Skill Bundle Structure

```
skills/<name>/
├── SKILL.md                  ← skill definition (YAML frontmatter required)
├── scripts/                  ← scripts (portable, auto-detect OS; `*.sh` or Python 3 stdlib)
│   └── *.sh / *.py
├── assets/                   ← data files for scripts (optional)
└── references/               ← supporting docs (loaded by SKILL.md as needed)
    └── *.md
```

### Frontmatter

```yaml
---
name: skill-name                    # Required. The /command name.
description: What the skill does    # Required. Include trigger phrases.
disable-model-invocation: true      # Optional. Prevents auto-triggering.
compatibility: node>=18, npm, git   # Optional. Documents runtime requirements.
license: Apache-2.0                 # Optional. License identifier.
---
```

Third-party skills used alongside these (referenced, not vendored, with pinned commits and licences): [THIRD_PARTY_SKILLS.md](THIRD_PARTY_SKILLS.md).
Subagents the orchestrating skills and commands spawn: [AGENTS.md](AGENTS.md).

## Consuming Skills

Most skills are copied by hand. The exceptions are the **gated project suite**, `architecture-doc` and
`research` (and `narrative` with `--with narrative-hook`), which `scripts/claude-toolkit/install.sh` installs for you — along with the helper scripts it depends on
and the correct flattened layout. **The installer is the supported install path for the suite**: a
hand copy is the usual way a sub-skill ends up one level too deep to be discovered, and only the
installer records the manifest that protects local edits on upgrade.

```bash
bash scripts/claude-toolkit/install.sh <target-repo-path>   # project suite + scripts + hooks
bash scripts/claude-toolkit/install.sh --no-skills <target> # scripts, hooks and agents; no skills
```

Everything else is a directory copy from `skills/` into `.claude/skills/` in the target repository. `architecture-doc` and `research` also need their subagents (and `architecture-doc` needs the `design` skill beside it), so install those two with the installer rather than by copying:

```bash
# Standalone skills — one directory each
cp -r skills/cdk-testing/               <target-repo>/.claude/skills/cdk-testing/
cp -r skills/terraform-testing/         <target-repo>/.claude/skills/terraform-testing/
cp -r skills/itsg-assessment/           <target-repo>/.claude/skills/itsg-assessment/
cp -r skills/nist-fedramp-assessment/   <target-repo>/.claude/skills/nist-fedramp-assessment/
cp -r skills/nist-csf-assessment/       <target-repo>/.claude/skills/nist-csf-assessment/
cp -r skills/create-spec/               <target-repo>/.claude/skills/create-spec/
cp -r skills/create-prd/                <target-repo>/.claude/skills/create-prd/
cp -r skills/red-team/                  <target-repo>/.claude/skills/red-team/
cp -r skills/occ-skill-creator/         <target-repo>/.claude/skills/occ-skill-creator/
cp -r skills/occ-skill-refactor/        <target-repo>/.claude/skills/occ-skill-refactor/
cp -r skills/rule-creator/              <target-repo>/.claude/skills/rule-creator/
cp -r skills/over-engineering-review/   <target-repo>/.claude/skills/over-engineering-review/
cp -r skills/workitems/                 <target-repo>/.claude/skills/workitems/

# Gated project suite — MUST be flattened; see "Flatten the project suite" below.
# Prefer the installer, which does this for you.
cp -r skills/project/build/             <target-repo>/.claude/skills/build/
cp -r skills/project/define/            <target-repo>/.claude/skills/define/
cp -r skills/project/design/            <target-repo>/.claude/skills/design/
cp -r skills/project/milestone/         <target-repo>/.claude/skills/milestone/
cp -r skills/project/plan-feature/      <target-repo>/.claude/skills/plan-feature/
cp -r skills/project/spike/             <target-repo>/.claude/skills/spike/
# ...then the orchestrator itself, WITHOUT re-copying the sub-skill dirs above:
mkdir -p                                <target-repo>/.claude/skills/project/
cp    skills/project/SKILL.md           <target-repo>/.claude/skills/project/
cp -r skills/project/references/        <target-repo>/.claude/skills/project/references/
```

### Flatten the project suite

This library nests the gated suite as `skills/project/<sub>/` for authoring, but that is **not** a
valid installed layout. Claude Code scans `.claude/skills/` exactly one level deep, and a skill's
slash command comes from its **directory name** — for project and personal skills the `name:`
frontmatter only sets the display label shown in listings.

| Installed path | Result |
|---|---|
| `.claude/skills/build/SKILL.md` | Discovered as `/build` |
| `.claude/skills/project/build/SKILL.md` | Never discovered — one level too deep |

Copying `skills/project/` wholesale into `.claude/skills/project/` therefore yields a `/project`
orchestrator whose six sub-skills are all invisible — and `/project` routes to them by bare name
(`/build`, `/define`, ...), so the workflow dead-ends at the first gate. Flatten the suite, as shown
above, or let the installer do it:

```bash
bash scripts/claude-toolkit/install.sh <target-repo-path>
```

Skills take effect immediately on the next Claude Code conversation in that repository.

### Prerequisite: the Claude Toolkit scripts

`/build` and `/start-feature-auto` invoke helper scripts by path. Copying the skill alone leaves
those instructions pointing at files that do not exist:

| Consumer | Requires | Why |
|---|---|---|
| `skills/project/build/` (`/build`) | `.claude/scripts/gcommit` | Commit Command Protocol D-03 — every sub-feature and assessment-refresh commit is file-based |
| `commands/start-feature-auto.md` | `.claude/scripts/codex-review.sh` | Step 7 Codex review before the feature closes |

A default `bash scripts/claude-toolkit/install.sh <target-repo-path>` installs both the suite and
these scripts together, so the dependency is satisfied automatically. It matters when the pieces are
installed separately — a hand-copied suite, or an install run with `--no-skills`. Without the
scripts, `/build` still runs but its commit step fails on a missing `gcommit`, and
`/start-feature-auto` records the review as skipped rather than blocking.

See [SCRIPTS.md](SCRIPTS.md#claude-toolkit) for everything the installer writes to the target.
