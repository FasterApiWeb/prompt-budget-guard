---
name: prompt-budget-guard
description: >
  Token cost intelligence. Trigger: tokens, cost, estimate, compress, pack,
  context window, budget, "how much will this cost", "trim my prompt".
version: 1.0.0-web
---

> **Web variant — no code execution required.**
> For more accurate estimates, use Claude Code with the full skill.

# Prompt Budget Guard

Commands: `/estimate` `/pack` `/compress` `/recommend`

**Approx:** chars ÷ 4 = tokens (English prose)

## Pricing (USD/1M tokens, 2026-04)

| Model      | Input  | Output | Cache Read | Cache Write |
|------------|--------|--------|------------|-------------|
| Haiku 4.5  | $0.80  | $4.00  | $0.08      | $1.00       |
| Sonnet 4.6 | $3.00  | $15.00 | $0.30      | $3.75       |
| Opus 4.6   | $15.00 | $75.00 | $1.50      | $18.75      |

Context: 200k tokens. Verify latest rates at Anthropic's pricing page.

## Commands

**`/estimate <text>`** — chars ÷ 4 = tokens; tokens × rate ÷ 1 000 000 = cost.
Show table: model | tokens | input $ | output $ | window %.

**`/pack <file list> --budget <n>`** — User pastes filenames + sizes. Claude
estimates tokens per file (chars ÷ 4), scores keyword overlap with `--query`,
greedily fills budget with highest-scored files. Lists included and excluded
files with token counts.

**`/compress <prompt>`** — Apply rules mentally. Report before/after token count and % saved.

**`/recommend <task>`** — Score complexity → low/medium/high →
Haiku/Sonnet/Opus. State rationale and estimated cost.

## Compression Rules

**Strip (zero loss):** filler openers (`Certainly!`, `I'd be happy to`),
meta-commentary (`please note that`, `as mentioned above`), verbose connectives
(`in order to` → `to`, `due to the fact that` → `because`), closing fluff
(`I hope this helps`, `Let me know if you have questions`).

**Deduplicate:** repeated instructions → keep most-recent; duplicate pastes →
keep one copy.

**Consolidate:** 3+ bullets on the same idea → one sentence; redundant steps →
merge.

**Never strip:** code blocks, technical terms, version strings, numbers,
constraints (`must`/`never`/`always`), user examples.

## Auto-Estimate Protocol

Trigger: context > 10k tokens or > 3 files. Show proactively:

```
~N in / ~M out tokens
Haiku $X | Sonnet $Y | Opus $Z | fills P % of 200k window
```

If cost > $0.05, ask: "Estimated ~$X on Sonnet. Proceed, or compress first?"
