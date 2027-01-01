# Effort and cost

Priors data of {{date}}.

{{notes}}

## 1. What each configuration costs

Averages of real T3 Code turns. **Subscription cost** scales the API price to what our plans work out to.

{{costs}}

- These figures follow what people use each model for. A model used for harder work looks slower and dearer.
- "Thin" means fewer than {{thin_users}} users. Expect those figures to move.
- Neon's figures per effort are less certain than other models'. As of December 2026, Priors files Neon turns with no stated effort under high.
- Not priced, because T3 Code has no figure for that effort: {{not_priced}}.

### Plan discount

{{plan_share}}

Cost changes when plan prices change, when usage changes, or both. The changelog separates the two.

## 2. Is effort above high worth it?

Only comparisons measured directly at both efforts are listed as points gained. Cost, time and token multiples are medians over the task types.

{{effort_gains}}

### The same check on identical tasks

From the benchmarks' own runs, in each benchmark's own units, at API prices.

{{effort_same_task}}

**Current policy:** {{capped}} run at high or below. Fable may use max for critical code review only. Opus, Sonnet and Haiku may go above high. If a capped model gains 5 points or more, the process asks whether to lift the cap.

- Each lab sets its own effort levels, so "high" isn't the same amount of reasoning everywhere. That is why the caps are set per model.
- Effort can't be tested where a model was measured at one effort only, which is common for human votes and finance. A cap there removes options; it doesn't show a loss of quality.

## 3. Same-task cost cross-check

T3 Code cost isn't like for like. Some benchmarks publish what each model cost on the same tasks. Scaled to our plans, these configurations are undominated:

{{same_task}}

This is side evidence. Picks use T3 Code cost.

## 4. The cheap tier

{{cheap_tier}}

Haiku is the cheap tier. Neon low replaces it for research and agentic bulk work.

## 5. How sensitive are the picks?

The standard pick at other tolerances, with our effort caps, with every model capped at high, and with no caps. The coverage rule applies throughout. A pick that changes easily is a close call.

{{sensitivity}}
