# How the picks are made

Priors data of {{date}}, version {{version}}.

{{notes}}

## 1. Method

1. **Choose the models.** For each family, the current model and the one released immediately before it, by release date. A model T3 Code doesn't offer is compared but never picked.
2. **Download one snapshot.** Raw scores come from Priors' dataset. Index scores, plan-adjusted cost, time and tokens come from its tool API. The run starts again if Priors publishes new data midway.
3. **Check the data** (section 4).
4. **Score nine kinds of work.** Each has an index: a weighted mix of benchmarks that fit it. An overall blend and its three domains give the broad picture.
5. **Work out direct coverage.** Priors fills in efforts nobody measured from the same model's other efforts, and still counts them as measured. **Direct coverage** is the share of an index measured at exactly that model and effort. A publisher's own separate setup of a model doesn't count, but the model isn't listed as missing that benchmark.
6. **Pick by stakes tier** (section 3).
7. **Compare with the last run,** write the changelog, and ask about anything where the data disagrees with our policy. The process never changes a weight, cap or drop by itself.

## 2. Indices and settings

{{indices}}

Every Priors call states these settings, because Priors' defaults change:

{{settings}}

- **Cost and time** come from T3 Code usage: the average real turn for that configuration, scaled to what our subscription plans work out to. It is one figure per configuration, the same for every task type.
- **Release cutoff.** Only models released since {{released_after}} get an index score. Older ones are compared on raw results. Moving the cutoff shifts every model's human-preference scores, so it stays fixed.
- **Human-preference scores depend on the pool.** They can move although no model changed. Check raw results before saying a model got better or worse.

## 3. Rules for picks

| Rule | Meaning |
|---|---|
| Eligible | At least {{min_direct}} direct coverage, offered in T3 Code, priced, and within the model's effort cap |
| Reference | The best eligible configuration. Tolerances are measured from it |
| Critical | The best eligible configuration, plus Fable max for critical code review |
| Standard | The cheapest eligible configuration within {{standard}} points of the reference |
| Routine | The cheapest eligible configuration within {{routine}} points |
| Fast | The quickest eligible configuration within {{standard}} points |
| Fallback | The best eligible configuration from a different model family than the standard pick |
| Other plan | The best eligible configuration on a different subscription from the standard pick |
| Bulk | The cheap tier, Haiku. Neon low replaces it for research and agentic work, and for agentic work it may have as little as 40% direct coverage. That is the only exception to the rule above |
| est. | Less than 100% direct coverage |
| Est. alternative | A higher score that is mostly filled in by Priors. Use it knowing that |
| Near-miss | A cheaper configuration that misses the cutoff by under half a point. Treat it as a tie |

- A gap of about 2 points or less is a tie. For human-preference benchmarks, overlapping 95% intervals are a tie. These are conventions, not statistical tests.
- **Effort caps.** {{capped}} run at high or below, because they gained little above it. Opus, Sonnet and Haiku may go higher.
- A new version of a capped family keeps the cap provisionally until it is confirmed.

## 4. Data checks

A failed check stops the run.

- Priors echoes the settings we sent.
- Costs follow T3 Code's cost per turn, and times equal its turn times. Priors accepts a wrong source name without an error, so the results are checked, not the request.
- Every configuration with T3 Code data comes back with a cost and a time.
- Every compared model has a score or a stated reason for each index.
- Every benchmark we use still exists. A renamed one is marked "not comparable with the last run".
- Costs from fewer than {{thin_users}} users are marked thin.

## 5. Benchmarks used

{{benchmarks}}

## 6. Decisions

OCC's user made all of these. The process can raise a question, but it never decides one.

| # | Decision | Status |
|---|---|---|
| D1 | Use Priors as the evidence source | Current. The process uses its public API; agents can use its MCP server for questions |
| D2 | Leave science out of every index | Current |
| D3 | Judge cost on the subscription basis | Current |
| D4 | Blend weights: development 50, business 30, knowledge 20 | Current |
| D5 | Drop Luna, Hydrogen and Carbon. Carbon's lead on writing was a tie with Opus high (the intervals overlapped) at about eight times the cost. Neon low covered what Hydrogen was good at | Current |
| D6 | Score work by task type: nine indices | Current |
| D7 | Use T3 Code usage for cost and time, although the study had recommended same-task benchmark cost. That is now side evidence | Current |
| D8 | One cheap tier, Haiku. Neon low covers research and agentic bulk | Current |
| D9 | Keep Sol and Terra | Replaced: Sol kept under D14, Terra dropped under D18 |
| D10 | Group by task type, not provider. Fall back to the closest capability on any provider | Current. Fallback now means a different family (D25) |
| D11 | Keep the process in its own document | Current: this file |
| D12 | Test the claim that effort above high is wasted | Done. True for some models only, and rechecked every run |
| D13 | Cap effort only where it makes sense: Fable, Astra, Sol and Neon at high, with Fable max for critical review | Current |
| D14 | Keep Sol on OCC's own experience, not on benchmark results | Current |
| D15 | Make the tolerance adapt to the task | Replaced by D17 |
| D16, D19 | Decide the final form later | Settled by D22 |
| D17 | Four stakes tiers: critical, standard, routine, bulk | Current |
| D18 | Drop Terra. Finance lost its only measured pick on another plan | Current |
| D20 | Consider pairing models so one covers another's weakness | Proposed in `pairing-guide.md`, not adopted |
| D21 | Have one top model from each provider review the work until it scores 9.5 | Done for the December study and for the design of this process |
| D22 | Run this as a repeatable process whose output is always current, with a dated changelog | Current |
| D23 | Compare each family's current model with the one released immediately before it, whatever the numbering | Current |
| D24 | Add Helium. Keep the dropped families out of the comparison | Current |
| D25 | With two versions per family, a fallback must come from a different family | Current |
| D26 | Replace Vibe Code Bench v1.1, which its publisher archived, with v1.1.1 | Current |
| D27 | Drop Agent Arena tool hallucination, which its publisher stopped updating, and share its weight among the other agentic benchmarks in proportion | Current |

## 7. Lessons

**Coverage**

- Check coverage at every effort, not only each model's best one (L1), and at the exact effort being recommended (L25). Count what is measured at *both* efforts when comparing two (L29).
- Before reading a capped result as a quality loss, check which efforts were measured at all (L16, L22).
- Apply the coverage rule to every pick, including fallbacks, bulk and hand-edited cells (L30).
- Search the data before calling something unmeasured, and report benchmarks that disagree instead of choosing one (L14). When a model is unranked, read what is missing before naming a cause (L9). A result in a publisher's own setup is still a result: ten of Haiku 4.5's were once reported as missing.
- Check that each benchmark is still being updated. A retired one never gets results for new models, and looks like a gap in the models.
- If no benchmark measures a quality, name the stand-in used. "Prose that doesn't sound like AI" isn't measured for these models; human preference is the nearest stand-in (L23).

**Cost and time**

- Find out where every figure comes from before relying on it (L6). A T3 Code turn is that configuration's typical turn, not this task (L7).
- When the method changes, recheck every earlier verdict, including drops (L8).
- A named source can be ignored without an error, and defaults can change. Name the source and check the result.

**Verdicts**

- Compare candidates with each other, not with the whole field (L2). Claim only what was run (L3), and check each claim against the table behind it (L4, L11, L18).
- Small gaps are ties (L5). Test whether a verdict holds at other tolerances (L12).
- Test rules of thumb about effort per model. They don't transfer between labs (L17).
- Don't build a noise estimate for an index: most benchmarks publish no intervals. An early attempt was withdrawn: it scaled ratings wrongly and assumed no noise where none was published (L19, L24).
- Offer a fallback on another subscription, because models on one plan can share a limit (L13). After a model leaves, look for slots that became empty (L21).
- Apply an exception only in the tier it was made for (L20).

**Presenting results**

- Ask how results should be grouped before building views (L10).
- Don't leave superseded advice next to current advice (L15). This set holds only the current version.
- In a pairing, quote each value at the effort that will run (L26), and start from the routing guide's pick (L27).

**Tools**

- Antigravity agents in T3 Code couldn't use the Priors MCP server. Give them the public HTTP API (L28).
- Generated slides, reports and maps contain mistakes. Check each one against `data/routing.json`.
