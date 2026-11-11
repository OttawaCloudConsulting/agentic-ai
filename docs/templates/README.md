# Templates

| Template | Use |
|---|---|
| [CLAUDE.workspace.md](CLAUDE.workspace.md) | Root `CLAUDE.md` for a multi-repo workspace: precedence, safety rails that each cite their deny, agent steering, an optional infrastructure-as-code block, verification and a control-matrix summary |
| [control-matrix.md](control-matrix.md) | What is enforced and how: per prohibited action, the mechanism, scope and behaviour on violation, plus the hooks' scope boundary and accepted over-blocks |

## Conventions the CLAUDE.md template encodes

- **"Never" cites its deny.** Every rule opened by "Never" ends with `(deny: <permission rule>)`, and that rule exists in `permissions.deny`.
  Anything not enforced reads "Do not".
  `scripts/claude-toolkit/verify-claude-md.sh` checks both, and fails on an uncited "Never".
- **One layer per tool block.** Usage instructions for an external tool (Codex, agy) live in exactly one layer — the user's `~/.claude/CLAUDE.md` or the project's — never both, so the two copies cannot drift apart.
- **Opting out of an installer block.** Both installers append a sentinel-guarded block (`<!-- BEGIN CLAUDE-TOOLKIT -->` … `<!-- END CLAUDE-TOOLKIT -->`, `<!-- BEGIN DEFENSIVE-PROTOCOL-V2 -->` …) only when the BEGIN marker is absent.
  To opt out, keep the BEGIN and END lines and delete everything between them: an emptied pair is left alone on every reinstall.

## Checking a CLAUDE.md

```bash
bash .claude/scripts/verify-claude-md.sh            # $CLAUDE_PROJECT_DIR/CLAUDE.md
bash .claude/scripts/verify-claude-md.sh path/to/CLAUDE.md
```

Install it as a PostToolUse hook with `bash scripts/claude-toolkit/install.sh --with claude-md-gate <target>`: it then runs only when the project-root `CLAUDE.md`, or a file listed in `claudeMdGate.files`, is edited, and a failure is shown to the model (exit 2) so it can correct the file.
Project values (`staleStrings`, `requiredLines`, `maxBytes`, `volatilePatterns`) go in `.claude/toolkit.config.json` → `claudeMdGate`.
