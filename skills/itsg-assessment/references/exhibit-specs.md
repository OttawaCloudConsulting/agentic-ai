# Exhibit Specs

> How exhibits are added to the phase outputs: agents write one spec per control, and `scripts/render_specs.py` renders every spec into Phases 1–4.
> Exhibit bodies are read from their source by line range at render time, never typed by an agent, so every exhibit can be verified.
> Read `phase-templates.md` (Citation Format, Evidence Exhibits) first.

ROOT is the assessment root. SPEC_DIR is a working directory outside ROOT holding one `{CONTROL}.json` per control, plus `PHASE1.json`.

## Who does what

- **Agents** write spec files only, one per control assigned to them. They change nothing under ROOT, start no sub-agents or forks, and validate each spec with `render_specs.py check`.
- **The main session** commits the phase outputs first (the baseline), renders all specs with `render_specs.py apply`, and runs `verify_exhibits.py`. An `APPROVED` Phase 4 document is never modified; the renderer skips it and says so. To re-render, restore only the renderer-owned outputs — `phase1-discovery.md`, `phase2-control-mapping.md`, `phase3-gap-analysis.md` and the Phase 4 documents under `package/documents/` — never `attestations.md` or `questionnaire/`. First check `git diff <baseline> -- <those paths>`: if anything other than exhibits changed since the baseline (a status, an approval, a response), stop and ask instead of restoring.

A control needs a spec when its Phase 4 document, Phase 2 section or Phase 3 entry cites a file with `code`, `config` or `documented` provenance.
Placeholder rows (starting `Evidence:`) and Phase 2 decision-table rows get no exhibits.

## Spec format

```json
{
  "control": "AC-3",
  "doc": "AC-3-Access_Enforcement.md",
  "exhibits": {
    "key": {"file": "aws/x.json", "start": 6, "end": 7},
    "key2": {"file": "code/web-app@1a2b3c4d/src/hooks.server.ts", "start": 90, "end": 94},
    "key3": {"file": "ARCHITECTURE.md", "root": "docs", "start": 250, "end": 250},
    "key4": {"file": "aws/elbv2.describe-target-groups.json", "start": 1321, "end": 1323, "note": "(1 of 11 HTTP target groups)"},
    "key5": {"query": "jq -r '.TargetGroups[] | .TargetGroupName' {ev}aws/elbv2.describe-target-groups.json | wc -l", "on": "aws/elbv2.describe-target-groups.json"},
    "key6": {"file": "aws/ecs.describe-task-definition.x.json", "start": 70, "end": 72, "redact": ["literal-secret-value"]}
  },
  "phase4": [{"req": "A", "response": "full new Response cell text with [[key]] tokens"}],
  "phase2": {
    "rows": [{"component": "cognito", "evidence": "full new Evidence cell text with [[key]] tokens"},
             {"component": "system", "nth": 2, "evidence": "targets the 2nd row labelled system"}],
    "replace": [{"old": "exact substring of a Notes line", "new": "replacement with [[key]] tokens"}]
  },
  "phase3": [{"old": "exact substring of the entry", "new": "replacement with [[key]] tokens"}],
  "corrections": ["one line per citation or claim corrected: old -> new, and why"]
}
```

- `file` is relative to `docs/evidence/`, or to `docs/` with `"root": "docs"`. Never a file under `docs/compliance/`.
- `query` is a read-only pipeline: programs from `jq`, `grep`, `ls`, `wc`, `zcat`, `cat`, `head`, `tail`, `cut`, `tr`, joined only by `|`. It runs without a shell (`scripts/safe_query.py`): redirection (including `2>/dev/null`), `;`, `&&`, `||`, shell loops, command substitution and `$VARIABLES` are refused, as are `awk`, `sed`, `sort` and `uniq`, which can write files or run commands. Do that work in `jq`: `sort`, `unique`, `group_by(.)` with `map({key: .[0], count: length})` for counts, `length`. Output is capped at 8 MB. Unquoted globs are expanded; quoted text is literal. A query can read any file, so the secret scan in `verify_exhibits.py` is what keeps a secret out of an exhibit. Write evidence paths as `{ev}aws/...` and document paths as `{docs}ARCHITECTURE.md`, never a literal `docs/`. The renderer runs it once per output where it is displayed: Phase 4 from ROOT (`{ev}` = `docs/evidence/`, `{docs}` = `docs/`), Phases 1–3 from `docs/evidence/` (`{ev}` empty, `{docs}` = `../`), so the displayed command reproduces the displayed output. `on` names the file it reads.
- `note` is appended to the exhibit title, for "(1 of N ...)".
- `redact` lists literal secret values inside the quoted lines. Nothing else is redacted. Check a value before reporting it as a secret: `[REDACTED]` is a placeholder, not a secret.
- `phase4.req` is the requirement label without parentheses (`A`, `a`); `""` for a single unlabelled row.
- `phase2.rows[].nth` picks one of several rows with the same component label (1-based, table order); exhibits of all of them group under one heading.
- Omit `phase4`, `phase2` or `phase3` when that output needs no change.

Phase 1 uses one spec, `PHASE1.json`, with `"control": "PHASE1"` and `"phase1": [{"section": "exact heading line", "old": "...", "new": "..."}]`. `section` is the lowest-level heading holding the text; bold text is not a heading.

## Tokens

`[[key]]` or `[[k1, k2]]` renders as `(Exhibit N)` or `(Exhibit 1, Exhibit 2)`, numbered per output in order of first use.
Put the token right after the citation, outside any parentheses: `` (`aws/x.json:6-7`) [[key]] ``.

## Writing the texts

- Phase 4 `response` and Phase 2 `evidence` are the whole new cell: keep every existing item, add tokens, fix citations. One line; `<br>` between items; `\|` for a pipe.
- Follow Citation Format: exact ranges, hyphen ranges, `code/` prefix, questionnaire response lines, section (never line) references to phase outputs, `attestations.md` for checkpoint statements.
- `attested` evidence is quoted verbatim inline, with `<` `>` as `&lt;` `&gt;`; no exhibit.
- A document whose terms forbid excerpts is cited by title and page; no exhibit.
- Do not remove or reword a `**Pending system-owner input:**` marker.
- Phase 3 `old` occurs exactly once in the entry; Phase 3 changes are limited to citations and tokens.
- Do not change status, rating, inheritance, provenance or applicability. Correct a claim only when the source contradicts it, and log it in `corrections`.

## Validate

```bash
python3 <skill>/scripts/render_specs.py check SPEC_DIR/{CONTROL}.json --root ROOT
```

Repeat until `errors: 0`. `check` never writes; only the main session runs `apply`.

## Hand-back

Specs written, exhibit count, controls skipped and why, every correction, citations not resolved, anything redacted.
