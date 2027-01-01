# Pairing guide (proposed, not adopted)

Priors data of {{date}}. The routing guide says which single model to use. This guide proposes when to add a second model that is strong where the first is weak. **The routing pick always comes first.**

No benchmark measures pairs. Every gain here is inferred from separate results and hasn't been tried.

{{notes}}

## 1. Proposed pairs

The producer is the routing guide's pick. The partner has the best measured result on the skill, within its effort cap, among models T3 Code offers.

{{pairings}}

- If the producer scores as well as the partner, the pair buys an independent view, not a measured improvement.
- Partners come from another lab, except for reading long sources and writing tests.
- If you can use only one model, use the routing guide's pick.

## 2. When to pair

| Tier | Proposal |
|---|---|
| **Critical** | Pair, and run the check before the output is used |
| **Standard** | Pair for anything that leaves the team: user documentation, sales copy, client finance, production code |
| **Routine** | Optional. Pair when others will rely on facts in the output |
| **Bulk** | Check a sample, for work without tools only |

## 3. Skill profile within the effort caps

Ranks among the {{offered_count}} models T3 Code offers: rank, value, effort. `=` marks a tie. A dash means no result within the cap. `‡` marks a result from a publisher's own setup, which has no cost of its own. Both profiles include those; the pairs above don't.

{{profile}}

## 4. Skill profile at any effort

What each model can do when effort isn't capped. `*` means the best result is above the cap, but the model is also measured within it. `†` means it is measured only above the cap.

{{profile_uncapped}}

## 5. Limits

- **Non-hallucination isn't error-finding.** It measures declining to answer rather than inventing. No benchmark here measures how well a model finds mistakes in another model's text. Bug Hunt does, but only for code.
- Whether a second lab helps is a hypothesis.
- A pair takes at least twice as many turns, and the checker's time is added to the producer's.
- Prose that "doesn't sound like AI" isn't measured for these models. Human preference is the nearest stand-in.

## 6. Open

1. Adopt this guide and its tier rules?
2. Try the documentation and bug-hunting pairs on real work first?
