# Overlays — generic core, project values

Toolkit components are generic.
Anything specific to one workspace — environments, accounts, repo names, CI provider, protected paths — lives in an overlay the workspace owns, so upgrading the toolkit never overwrites it and the generic file never has to be forked.

| Need | Mechanism | Installer behaviour |
|---|---|---|
| Project-only rule, or project procedure for a generic rule | `.claude/rules/<name>.local.md` | never installed or overwritten by the toolkit |
| Project values for a generic skill | `.claude/overlays/<skill>.md` — a values table the skill reads first | never installed or overwritten |
| Project values for a generic hook | `.claude/toolkit.config.json`, keyed by component (`hardBlock`, `commitHook`, `claudeMdGate`, `planDocGuard`, `narrativeHook`) | created from `scripts/lib/toolkit.config.template.json` if absent, never overwritten |
| Frontmatter tweak to a shipped skill or agent (for example `disable-model-invocation`) | `.claude/toolkit.config.json` → `skillFrontmatter.<skill>.<key>` or `agents.<name>.<key>` | applied after copy, recorded in the manifest, re-applied on every upgrade |
| Additional project skill | any `.claude/skills/<name>/` the toolkit does not ship | never touched |
| A deliberate local edit of a shipped file | edit it, then re-run the installer with `--accept-local` | kept on every upgrade; the upstream version is written beside it as `<file>.upstream` |

Skills that read an overlay stop and ask when it is missing or incomplete; they never guess project values.

Templates: [examples/overlays/](../examples/overlays/README.md).

## Install manifest and local edits

Every installer records what it wrote in `.claude/.toolkit-manifest.json`: per file, the target path, the installer, the source path, the source and written sha256, the library commit and any frontmatter overrides.
On a reinstall each file is classified before anything is written:

| Target file | Result |
|---|---|
| absent | added |
| unchanged since it was installed | updated to the new upstream version (or left alone if upstream did not change) |
| edited since it was installed | **kept**; the new upstream version is written beside it as `<file>.upstream`; the installer exits 3 |
| accepted with `--accept-local` | kept on every later upgrade; `<file>.upstream` is refreshed when upstream moves; a further edit needs `--accept-local` again |
| present but not in the manifest (first run) | treated as unmodified if it equals the current upstream file or any committed version of it in the library's git history; otherwise kept as an edit |

`--force` overwrites every edited file with the upstream version.
`.upstream` files never end in `.md`, so they never load as rules.
Override a frontmatter key through `toolkit.config.json` instead of editing a shipped `SKILL.md`: an override survives upgrades without ever being flagged as a local edit.

The installers need the whole library checkout: they source `scripts/lib/install-common.sh`, and a copy of one installer directory taken on its own refuses to install.
