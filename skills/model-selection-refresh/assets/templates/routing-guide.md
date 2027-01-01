# Routing guide

**The current picks**, from Priors data of {{date}}. Always name a model with its version and effort, for example "Opus 5.6 high".

{{notes}}

## 1. Which tier?

| Tier | Use it for | Rule |
|---|---|---|
| **Critical** | Mistakes are expensive or hard to undo: production changes, security review, client-facing finance figures | The best eligible configuration |
| **Standard** | Normal feature work, documentation, analysis. Start here | The cheapest within {{standard}} points of the best |
| **Routine** | Easy to check, low stakes: drafts, internal notes, exploring, repeat runs | The cheapest within {{routine}} points |
| **Bulk** | Many small jobs: searching, sorting, formatting | The cheap tier |

**Fast** is the quickest within {{standard}} points. **Fallback** is the best from another model family, for when the standard pick is unavailable or stuck. **Other plan** is the best on another subscription, for when a plan's limit runs out.

## 2. Picks

Each cell shows index score (cost per turn, time per turn).

{{routing}}

- **est.** The score is partly filled in by Priors. The share measured at exactly this model and effort is given.
- **Est. alternative.** A higher score, but under {{min_direct}} of it is measured. Use it knowing that.
- **Near-miss.** Misses the cutoff by under half a point and costs less. Treat it as a tie.
- **Override.** Our choice of Neon low for bulk research and agentic work, instead of the cheap tier.
- **None.** Nothing qualifies. For another plan, use judgement: the best model on that plan at high effort.
- **Thin cost data.** The cost comes from fewer than {{thin_users}} users.

Tolerances are measured from the reference, the best eligible configuration within the effort caps:

{{reference}}

## 3. Newest versions that can't be picked yet

{{newest_gaps}}

An older version in the table above may only be there because its successor hasn't been measured.

## 4. Models and effort limits

{{roster}}

**Sol** is kept on OCC's own experience, not on benchmark results. {{sol}} It is also a second OpenAI option when other plans hit their limits. Don't use it for research or review, where the table above has better picks.

## 5. Work no benchmark covers well

These are judgement calls.

{{judgement}}

## 6. Limits

- Cost and time are one figure per configuration, the same for every task type.
- UI, documentation, sales copy and part of agentic rest on human votes.
- Human votes show what people prefer, not what is correct.
- Each subscription has its own limit, and Fable and Opus share one weekly limit. Use the other-plan pick when a limit runs out. Costs assume a plan is fully used, so real cost per turn can be higher.
- The tolerances are an OCC convention, not a statistical test.
- New results arrive daily. Picks for models released in the last few weeks are the likeliest to change.

## 7. Short version for agent instructions

A proposed table for `AGENTS.md`. Nothing applies it automatically.

{{agents_table}}
