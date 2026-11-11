# agentic-ai

A library of drop-in agentic AI configurations for Claude Code and Kiro: commands, skills, rules, and scripts. No runtime code. Copy content into other repositories where it is consumed.

## What's Here

### Skills

Multi-file bundles — a `SKILL.md` plus supporting scripts and references. Copy the whole directory to `.claude/skills/<name>/` in your project and invoke with `/<skill-name>`.

Covers: CDK testing, Terraform testing, compliance assessments (ITSG-33, NIST FedRAMP, NIST CSF), PRD creation, skill authoring, and rule creation.

→ [docs/SKILLS.md](docs/SKILLS.md)

### Commands

Single-file markdown workflows. Copy to `.claude/commands/` and invoke with `/<command-name>`.

Covers: session catchup/handoff, feature start, investigation, documentation refresh, and compliance auto-assessment.

→ [docs/COMMANDS.md](docs/COMMANDS.md)

### Rules

Always-on behavioral guidelines loaded automatically from `.claude/rules/`. Not invoked — they shape the model's reasoning on every turn.

Covers: defensive protocol (anti-slop, epistemology, session management), CDK, Terraform, Crossplane v1/v2, and Kubernetes best practices.

→ [docs/RULES.md](docs/RULES.md)

Always-loaded context is a budget: where to put guidance (hook, skill or rule) and how to measure it → [docs/CONTEXT-BUDGET.md](docs/CONTEXT-BUDGET.md)

### Subagents

Frontmatter-defined subagents (investigator, feature planner and implementer, architecture scanner and synthesizer, research analyst and red team, over-engineering reviewer) that the orchestrating commands and skills spawn by name. Installed to `.claude/agents/` by the claude-toolkit installer.

→ [docs/AGENTS.md](docs/AGENTS.md)

### Solutions

Multi-construct kits combining agents, skills, and MCP configurations into complete workflows. Copy agents to `.claude/agents/`, skills to `.claude/skills/`, and MCP config to `.mcp.json`.

Covers: AWS Well-Architected Framework review (pre-deployment design review from code and documentation).

> [docs/SOLUTIONS.md](docs/SOLUTIONS.md)

### Scripts

Shell script bundles copied to `scripts/` and run directly from the terminal. Not Claude Code content.

Covers: the claude-toolkit and defensive-protocol installers (an install manifest that never overwrites local edits, a deny baseline, a hard-block hook for IaC mutation, force-push and protected paths, a CLAUDE.md decay gate, a drift report), skill benchmarking, and a Bedrock model-entitlement check.

→ [docs/SCRIPTS.md](docs/SCRIPTS.md)

Project values for the generic components live in overlays and `.claude/toolkit.config.json` → [docs/OVERLAYS.md](docs/OVERLAYS.md).
Templates for a workspace CLAUDE.md and control matrix → [docs/templates/](docs/templates/README.md).
Running one workspace against two model providers → [docs/PROVIDERS.md](docs/PROVIDERS.md).

## Kiro

Parallel equivalents for Kiro: powers (keyword-activated workflow bundles) and steering (always-on guidance). See `kiro/README.md`.
