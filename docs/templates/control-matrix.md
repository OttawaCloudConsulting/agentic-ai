# Control matrix — template

Copy this file into a workspace (for example `docs/control-matrix.md`), fill in the rows that apply, and point `hardBlock.controlMatrix` in `.claude/toolkit.config.json` at it so every block message names it.
It records what is actually enforced and what only reads as if it is.

## Matrix

| Prohibited action | Mechanism | Scope | On violation |
|---|---|---|---|
| Local `apply`, `destroy`, `import`, `taint`, `untaint`, `refresh`, `force-unlock`; mutating `state` and `workspace` verbs (`terraform`, `terragrunt`, `tofu`) | `permissions.deny` (deny baseline `iac` set) + `hard-block.sh` exit 2 | project | hard block |
| Force-push (`--force`, `-f`, `--force-with-lease`, `--mirror`, `+refspec`, `:+refspec`) | deny (`core` set) + `hard-block.sh` exit 2 | project | hard block |
| `codex review --uncommitted` (sends every untracked file to an external service) | deny (`core` set) + `hard-block.sh` exit 2 | project | hard block |
| Any mutation of a protected path (`hardBlock.protectedPaths`; `x` and `/x` project-rooted, `//x` absolute) | `Edit(<glob>)` / `Edit(<glob>/**)` denies (generated) + `hard-block.sh` exit 2 (deny by default: only read-only commands may touch it) | project | hard block |
| Running a deploy wrapper (`hardBlock.wrapperScripts`) | `hard-block.sh` exit 2 | project | hard block |
| Bulk staging, `git commit -a` | deny (`core` set) | project | hard block |
| `chmod +x` and other executable-bit modes | deny + `chmod-block.sh` exit 2 | project | hard block |
| Heredoc or multi-line `-m` commit message | `block-heredoc-commit.js` deny | project | hard block |
| Claude authorship line in a commit message or PR body (`commitHook.blockAuthorship`) | `block-heredoc-commit.js` deny | project | hard block |
| `rm` recursive + force, `git reset --hard`, `rebase`, `branch -D`, `commit --amend`, push with `--delete` or a computed argument, `DROP`, `migrate` | `high-risk-gate.sh` ask | project | **pause only** — under `defaultMode: auto` an `ask` may be resolved by the classifier, not a human |
| Bare `codex exec` (nudge toward `codex-review.sh`) | `high-risk-gate.sh` ask | project | **pause only**, same limit |
| `<project-specific row>` | `<deny / hook / soft_deny / prose>` | `<project / user>` | `<hard block / pause / advisory / none>` |
| Anything phrased "Do not" | prose | — | **no enforcement** |

A "Never" in `CLAUDE.md` always cites the deny that backs it; anything unenforced reads "Do not".
`scripts/claude-toolkit/verify-claude-md.sh` checks that rule.

## Switching a rule off

`hardBlock` keys that are absent take the defaults.
`"iacBinaries": []` switches the IaC rule off (for a workspace whose deploys run locally by design); `"forcePush": false` and `"codexUncommitted": false` switch those rules off.
These flags turn off the hook only: the matching `permissions.deny` rules from the deny baseline (`core`, `iac`) stay in force until you remove them from the settings file.
A deploy run through a script (for example the `terraform-testing` skill's `test-terraform.sh --deploy`) is not seen by the IaC rule; list such scripts in `wrapperScripts` to block them.

## Scope boundary of the hooks

The hooks parse the command text (`scripts/defensive-protocol/hooks/lib/cmdparse.py`).
**Literal shell syntax is in scope**: argument order, `;` `&&` `||` `|` `&` and newlines, backslash-newline continuations, `$( )` and backticks, `( )` and `{ }` groups, `bash -c` / `sh -c` bodies, `eval`, `xargs`, `sudo`, `time`, git global options (`-C`, `-c`), a `cd` / `pushd` earlier in the command, and an IaC verb or force refspec computed by `$( )` or `$VAR` (blocked, because the verb cannot be known).

Paths are checked after one expansion step: brace expansion, `$HOME` / `$PWD` / `$CLAUDE_PROJECT_DIR`, filesystem globbing under every candidate directory (the payload cwd, every `cd` / `pushd` target, every `git -C` / `--work-tree` and IaC `-chdir=` / `--working-dir` value), and, when a word still holds an unknown `$VAR`, the text from a protected literal prefix onward.
`<( )` and `>( )` are parsed as commands, and a herestring fed to a shell (`bash <<< '...'`) is parsed as a command.
A program that acts on a whole directory (`rm`, `rmdir`, `mv`, `rsync`, `chmod`, `chown`, `find` with an action, `git rm|clean|checkout|restore|mv|stash`) is blocked when it names a directory that contains a protected path.

**Out of scope, a documented gap**:

- a command whose binary is not a literal token — `$TF apply`, a shell alias or function, `python -c` / `node -e` / `perl -e` code that runs a process, or a script written to disk and then run;
- a string piped into a shell (`echo '...' | bash`, `base64 -d | sh`), or a command string handed to a program that is not a shell (`su -c`, `watch`, `ssh host '...'`, `xargs sh` with stdin input);
- option abbreviations (`rm --rec --fo`) and keyword obfuscation (`DROP/**/TABLE`) — deliberate evasion, not a plausible accident;
- tree-wide git operations that name no path (`git clean -fdx`, `git reset --hard`, a branch switch) — they rewrite protected files without mentioning them;
- a protected path assembled from variables other than the three above, or reached through a symlink created earlier.

A workspace that wants its hook configuration itself protected lists `.claude/toolkit.config.json` in `protectedPaths`: the file can then be read but not deleted or rewritten from Bash.
The hooks are a backstop against the accidental case; the permission denies and a CI-only apply boundary are the controls that matter.

## Known over-blocks (accepted)

The parser over-approximates rather than miss:

- **Every token position.** `echo terraform apply` (unquoted) is blocked, because `terraform` followed by `apply` appears in one segment. Quoted prose (`echo "run terraform apply in CI"`, `git commit -m "fix: block terraform apply"`, `grep -rn "terraform apply" docs/`) is one token and passes.
- **Heredoc bodies** are scanned line by line as commands.
- **Substitution text** is parsed wherever it appears, including inside single quotes (`echo '$(terraform apply)'`), and every word after a shell (`bash x y`) is parsed as a possible command string.
- **Every `cd` counts.** A `cd` inside a subshell or behind `||` is treated as if it applied to the rest of the command.
- **Unresolvable `cd`.** With protected paths configured, a command that runs a non-read-only program after `cd "$X"` (or `cd -`, `cd $(…)`) is blocked.
- **A computed IaC argument** (`terraform $VERB`, `terragrunt run --all -- $X`) is blocked unless it is the value of a known option (`--working-dir "$X"`, `-var-file="$F"`) or follows a literal read-only subcommand (`plan`, `validate`, `show`, `state list`, ...).

Workaround when a legitimate command is refused: write the text to a file with the `Write` tool and have the command read the file, or run the command in a terminal outside the session.

## Reading a protected path

A command touching a protected path is allowed only when every segment's leading program has no write mode:
`cat`, `head`, `tail`, `grep`, `egrep`, `fgrep`, `ls`, `wc`, `stat`, `realpath`, `dirname`, `basename`, `echo`, `printf`, `cut`, `tr`, `test`, `[`, `cd`, `pushd`, `popd`, `pwd`, `true`, `false` — plus `git diff`, `log`, `show`, `status`, `blame`, `ls-files`, `check-ignore`.
A redirect into a protected path is blocked even after a read-only leader.
Everything else is refused, including tools that look read-only: `sed -n 'w path'`, `awk '{print > path}'`, `sort -o`, `diff --output`, `yq -i`, `find -exec` and `rg --pre` all write or execute, and the set of such options is open-ended.

## Malformed configuration

Both `hard-block.sh` registrations carry `"onFailure": "block"`: Claude Code otherwise lets a tool call through when a `PreToolUse` hook times out or exits with anything but 2.
The hook also enforces its own time budget and blocks on overrun, and its wrapper turns any parser exit other than 0 or 2 into a block.

A `toolkit.config.json` that is not valid JSON, or has a wrong-typed `hardBlock` key, makes `hard-block.sh` block every Bash call.
The one call still allowed is an `Edit` or `Write` of `.claude/toolkit.config.json` itself, so the session can repair it; otherwise fix it in a terminal.

## Where each control lives

| Control | Location |
|---|---|
| Deny rules | `.claude/settings.local.json` (default) or `.claude/settings.json` (`--deny-target shared`) |
| Hooks | `scripts/defensive-protocol/hooks/`, `.claude/hooks/` |
| Hook configuration | `.claude/toolkit.config.json` |
| Fixture suites | `tests/hard-block.bats` and `tests/hooks.bats` in the toolkit repository |

No managed policy sits above project scope unless one is installed, so any deny is removable by anyone with write access to the settings file.
