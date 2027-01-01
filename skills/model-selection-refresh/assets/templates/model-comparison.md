# Model comparison

Priors data of {{date}}. Scores are index scores from 0 to 100 at each model's best effort, unless a table says otherwise. "est." means part of the score is filled in from the model's other efforts; the share measured directly is in brackets.

{{notes}}

## 1. Overall and by domain

{{domain_scores}}

## 2. By task type

{{task_scores}}

These are best scores at any effort, including efforts our caps don't allow. For what to use, see `routing-guide.md`.

## 3. Is the new version better?

Index scores can move because the pool of models changed, so read the raw results first.

{{versions}}

## 4. Models with no index score

These aren't ranked: either too little of the index is measured, or the model is older than the release cutoff in `PROCESS.md`. Their raw results are listed instead.

{{not_ranked}}

## 5. Raw results

Each model's best published result, with its effort. A dash means no result. ‡ means the publisher's own setup (see "Results from a separate setup").

{{raw}}

### Human votes, with intervals

Overlapping intervals are a tie.

{{preference}}

### Results from a separate setup

The same model, tested in a setup the publisher defines, such as its own reasoning setting. These are real results. Priors keeps them apart from the configuration that has a cost and a time, so they don't count towards direct coverage and can't support a pick.

{{setups}}

## 6. Strengths and weaknesses

Rank on each skill among the models T3 Code offers, at each model's best effort, including efforts above our caps.

{{strengths}}

## 7. Value for money

A configuration is **undominated** when no other compared configuration scores at least as well and also costs (or takes) no more.

{{dominance}}

Models that are priced but never undominated on cost: {{never_undominated}}.

## 8. Alternatives outside this comparison

{{alternatives}}

Listed so we notice them. Whether our tools can run them hasn't been checked.

## 9. Limits

- Benchmarks marked as Arena are human votes, mostly at one effort per model.
- A low rank doesn't make a model useless: cheap models lose quality rankings by design.
- **Not measured:** live web research, architecture, whether documentation is correct (only whether people prefer it), and design beyond web front ends. The research index is mostly recall without looking anything up.
- Pro variants rarely have results on these benchmarks, so Priors can't judge them.
