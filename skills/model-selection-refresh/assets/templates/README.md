# Model selection with Priors

Which AI model and reasoning effort OCC should use for each kind of work, based on public benchmark data from [Priors](https://mypriors.com).

**This is the current version.** It was built from Priors data of {{date}} (version {{version}}, published {{published}}) and replaces every earlier one. What changed since the last run is in `{{changelog}}`.

## Start here

| Document | Answers |
|---|---|
| `routing-guide.md` | Which model do I use for this task? |
| `pairing-guide.md` | When is it worth adding a second model to check the first? **A proposal, not adopted** |
| `model-comparison.md` | How do the models compare, and is the new version better than the last? |
| `effort-and-cost.md` | What does each model cost, and when is more effort worth it? |
| `PROCESS.md` | How were the picks made, what was decided, and what went wrong along the way? |
| `{{changelog}}` | What changed since the last run? |
| `data/` | The figures behind every table |

{{notes}}

## Models compared

Each family's current model and the one released immediately before it. A **configuration** is one model at one effort, for example "Opus 5.6 high".

{{models}}

Luna, Terra, Carbon and Hydrogen were dropped in December 2026 and are never picked.

## Work profile

- **Main work:** software development.
- **Also:** research, design and documentation.
- **Supporting work:** sales, marketing, finance and data analysis.
- **Excluded:** science and scientific analysis. Priors' default index gives science about a third of its weight, so we use our own indices.

## Open decisions

{{questions}}

Also open: whether to adopt the pairing guide, and a trial of its strongest pairs on real work.

## Data files

| File in `data/` | Contents |
|---|---|
| `routing.json`, `routing.txt` | Every pick with score, cost, time and direct coverage |
| `sensitivity.json` | Standard picks at other tolerances and effort caps |
| `coverage.json` | Which efforts are measured on each benchmark, and direct coverage per index |
| `summary.json`, `dominance.json` | Best score per model and index; configurations nothing else beats |
| `effort-check.json`, `same-task-effort.json` | What xhigh and max add over high |
| `same-task.json` | Benchmarks' own cost for the same tasks, on the subscription basis |
| `profile.json`, `profile-uncapped.json`, `pairings.json` | Skill ranks and proposed pairs |
| `benchmarks/<id>.json` | One benchmark's results as published, for the whole field |
| `index/<index>-<view>.json` | Priors' rankings and trade-off points for one index |
| `changelog.json` | Every change since the last run |
| `policy.json`, `families.json`, `t3-catalog.json`, `meta.json` | The settings, families, available models and data version used |
| `benchmark-catalog.json`, `plan-values.json`, `priors-guide.json` | Priors' benchmark list, plan values and own documentation |

## Credits

Data comes from Priors and the benchmark publishers linked in `PROCESS.md`. Some publishers limit reuse of their scores, so keep this set private.
