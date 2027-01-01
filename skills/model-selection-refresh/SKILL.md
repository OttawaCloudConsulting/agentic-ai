---
name: model-selection-refresh
description: >-
  Refresh OCC's AI model-selection study from live Priors (mypriors.com)
  benchmark data and republish it to its NotebookLM notebook: rankings, the
  routing guide, the pairing proposal, a dated changelog and eight artifacts.
  Use when new models or benchmark data are out and the study should be
  re-run, or to check whether a refresh is worthwhile. Invoke explicitly with
  /model-selection-refresh.
disable-model-invocation: true
---

# Model selection refresh

Scripts do the work. You run them, pass policy questions to the user, read the slides and infographic, and report. Never edit a generated pick, score or table.

`S` is this skill's `scripts/` folder and `R` is the run folder. In this repository `R` is `scratch/model-selection/` in the **main checkout** (find it with `git worktree list`), so every worktree shares one history.

## Needs

- `python3` with `openpyxl`, and `nlm` signed in (`nlm login --check`). No Priors key.
- `R/local.json`: `{"notebook": {"id": "...", "title": "..."}, "refuse": ["ids never to touch"], "min_allowance": 40}`. Notebook ids and Priors data stay out of this public repository, because some publishers limit reuse of their scores.

## A run

1. **Save the T3 Code catalog.** Call `orchestrator_capabilities`. Write its answer to a JSON file, or write `{"models": [ids]}` with the ids of every provider that can run child tasks. The default answer is a short list, so also search for each compared family whose current or previous model is missing from it, and add any hit. If the tool is unavailable, stop: picks can't be approved without knowing what T3 Code offers.
2. **`python3 S/refresh.py --root R run --catalog FILE`** downloads, checks, analyses and writes `R/staging/`. It ends early when nothing relevant changed; `--force` overrides that. `check` in place of `run` only reports whether a refresh is worthwhile.
3. **Add explanation if it helps.** Write `{"routing-guide": "text", ...}` to a file and run again with `--force --notes FILE`. Write no numbers except in model names, or the run stops: the tables hold the figures.
4. **Ask for approval.** Show the user the changed standard picks, every policy question the run printed, evidence gaps, any notes, chats and labels in the notebook that publishing would delete, and a link to the staged changelog. If an answer changes policy, edit `assets/policy.json` or `assets/families.json`, run again and show the new result. Put a question's key in `settled_questions` once answered, so it isn't asked again.
5. **After the user approves: `approve`, then `publish`.** Publishing backs up the old artifacts, **permanently deletes everything in the notebook**, uploads the staged files, reads each one back, and only then makes them `R/current/`. Expect about 10 minutes, so run it in the background.
6. **`artifacts`** creates the eight artifacts and checks them. Run it again until nothing is being created or retried.
7. **Read the ones marked "needs reading".** Look at every page. Compare each pick and figure with `R/current/data/routing.json`. It passes only with no wrong pick or figure, no blank where the guide has a value, "None" where the guide has no pick, and pairing shown as a proposal. Record it: `verdict KEY pass`, or `verdict KEY fail "slide 6: UI bulk is blank" ...`. Then run `artifacts` again to retry failures.
8. **After three failed attempts,** show the user the errors. `accept KEY` records that they accept them.
9. **Report:** picks that changed, questions still open, accepted artifact errors, and that audio content isn't checked. Offer the table in section 7 of `routing-guide.md` for `AGENTS.md`. Don't apply it yourself.

## If something stops

- A message starting `STOPPED:` says what failed. Nothing later has happened.
- **Interrupted while publishing or making artifacts:** run the same command again. It continues from `R/state.json`. Until it finishes, the notebook may be incomplete.
- **Content or labels the user hasn't seen:** they were left alone. `approve` lists them and stops once; show them to the user, then `approve` and `publish` again if they agree.
- **"Left alone because this run didn't make them":** tell the user. After an interruption it can be a duplicate artifact of ours, but nothing proves it, so never delete it without asking.
- `status` shows the stage. `discard` drops a staged run that hasn't started publishing.
- **The same source keeps reading back differently:** NotebookLM is reformatting it. Compare the two texts, fix `plain()` in `scripts/publish.py` or the template, and never skip the check.
- **Cost or time source check failed:** Priors accepts unknown source names without an error, so its names have probably changed. Find the new one and update `index_settings`. Never skip the check.
- **A benchmark is gone:** the user chooses a replacement. Don't pick one.

## First run in a new folder

`run` needs an earlier result in `R/current/` to compare with. `python3 tests/december.py STUDY R/current/data` converts the December 2026 study into one.

## Change the process

- Policy lives in `assets/policy.json`, families in `assets/families.json`, document text in `assets/templates/`, artifact prompts in `assets/artifacts.json`. Keep scores out of all of them.
- `versions_compared` is 2: the current model and the one released immediately before it, by release date.
- Try changes in a separate run folder with its own test notebook, and list the real notebook under `refuse`.
- Tests: `python3 -m unittest discover -s tests`. Set `MODEL_SELECTION_STUDY` to the December study folder to include the exact replay.
