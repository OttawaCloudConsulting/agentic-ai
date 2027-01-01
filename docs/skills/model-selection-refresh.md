# Model Selection Refresh

**Source:** `skills/model-selection-refresh/`
**Command:** `/model-selection-refresh`
**Activation:** Manual only

## Description

Re-runs OCC's AI model-selection study against live [Priors](https://mypriors.com) benchmark data and replaces the contents of its NotebookLM notebook, so the notebook always holds the current version. A dated changelog records what changed since the last published run.

Each model family is compared by its current model and the one released immediately before it.

## Requirements

- Python 3 with `openpyxl`
- The [`nlm`](https://github.com/jacob-bd/gemini-notebook-mcp-cli) command line, signed in to NotebookLM
- T3 Code, to learn which models can be run
- A run folder with a `local.json` naming the target notebook. Priors data and notebook ids stay there, outside this repository

## Workflow

| Step | What happens | Who |
|---|---|---|
| Fetch and check | Downloads one Priors snapshot. Stops if settings, cost source, time source or benchmarks aren't what we asked for | Script |
| Analyse | Rankings, routing picks by stakes tier, effort gains, costs, skill profiles, proposed pairs | Script |
| Compare | Ends early if nothing relevant changed. Otherwise writes `changelog-YYYYMMDD.md` and six documents | Script |
| Approve | Changed picks and policy questions | **You** |
| Publish | Backs up artifacts, empties the notebook, uploads, and reads every source back | Script |
| Artifacts | Two audio overviews, two slide decks, report, infographic, mind map and data table, checked against the data | Script, with an agent reading the slides and infographic |

Publishing permanently deletes what was in the notebook. It happens only after approval, and only if the notebook's id and title both match the configured target. An interrupted run continues where it stopped.

## Files

| Path | Purpose |
|---|---|
| `SKILL.md` | Instructions for the agent |
| `assets/policy.json` | Index weights, tiers, effort caps, tolerances. Only people change it |
| `assets/families.json` | Model families to compare, drop or ignore |
| `assets/artifacts.json`, `assets/templates/` | Artifact prompts and document text |
| `scripts/refresh.py` | Command line. The other scripts are its modules |
| `tests/` | Full process against synthetic data, plus an exact replay of the December 2026 study when its files are available |

## Limits

- What the audio overviews say isn't checked.
- NotebookLM artifacts often contain mistakes. Each is tried up to three times, then you decide whether to accept it.
- `nlm` is unofficial and can break when NotebookLM changes.
