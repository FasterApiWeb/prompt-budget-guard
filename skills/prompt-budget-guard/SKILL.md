---
name: prompt-budget-guard
description: >
  Token cost intelligence for Claude prompts. Auto-load when user mentions:
  tokens, cost, estimate, compress, pack files, context window, budget,
  expensive, how much will this cost, too long, trim prompt, optimize context.
version: 1.0.0
author: Tirth Patel (github.com/tirth8205)
allowed-tools: Bash Read Write
---

# Prompt Budget Guard

## Overview

`prompt-budget-guard` (`pbg`) is a token-cost intelligence layer for Claude and
other LLM workflows. It counts tokens, estimates API cost across models, packs
files into a token budget using BM25 relevance ranking, semantically compresses
prompts, recommends the cheapest model for a given task complexity, enforces
daily spend limits, and generates cost-summary reports — all from the `pbg` CLI
or the MCP server. Claude loads this skill whenever the user mentions tokens,
cost, context windows, prompt compression, file packing, budget limits, or
phrases like "how much will this cost" or "trim my prompt". Available commands:
`/estimate`, `/pack`, `/compress`, `/recommend`, `/budget`, `/report`.

---

## Pricing Reference (always in context)

Prices are in **USD per 1 million tokens**. Cache rates are derived from the
input price: `cache_read = 10 %` of input price, `cache_write = 125 %` of
input price.

| Model            | Input $/1M | Output $/1M | Cache Read $/1M | Cache Write $/1M | Context Window | Cache Eligible |
|------------------|------------|-------------|-----------------|------------------|----------------|----------------|
| Haiku 4.5        | $0.80      | $4.00       | $0.08           | $1.00            | 200 000 tokens | Yes            |
| Sonnet 4.6       | $3.00      | $15.00      | $0.30           | $3.75            | 200 000 tokens | Yes            |
| Opus 4.6         | $15.00     | $75.00      | $1.50           | $18.75           | 200 000 tokens | Yes            |

> **Canonical source:** `core/pricing.toml` in this repository. Run
> `pbg version` to confirm the pricing snapshot your install is using.
> Prices may change; check the Anthropic pricing page for the latest rates.

---

## Commands

### `/estimate <prompt>`

**What it does:** Counts the tokens in `<prompt>` and prints a cost table for
every model. Shows token count, percentage of each model's context window used,
and estimated input cost.

**Inputs:** A prompt string (quote it when using the CLI).

**Outputs:** Token count, cost-per-model table, context-window-fill percentage.

**Example:**

```bash
pbg estimate "Summarise this codebase and suggest refactors"
pbg estimate "$(cat system_prompt.txt)" --compare   # side-by-side all models
```

```
Tokens : 312
Model         Input cost   Output cost  Window used
Haiku 4.5     $0.000250    $0.001248    0.16 %
Sonnet 4.6    $0.000936    $0.004680    0.16 %
Opus 4.6      $0.004680    $0.023400    0.16 %
```

---

### `/pack <files> --budget <n>`

**What it does:** Ranks the listed files by BM25 relevance to an optional
`--query`, then greedily includes files until the token budget `<n>` is
reached. Files that do not fit are listed as excluded with their token counts.

**Inputs:** One or more file paths (globs supported), `--budget N` (token
limit), optional `--query "..."` to guide relevance scoring.

**Outputs:** Packed-file list with per-file token counts, total tokens used,
tokens remaining, and excluded files.

**Example:**

```bash
pbg pack src/**/*.py --budget 40000 --query "authentication middleware"
```

```
Packed 7 / 12 files  (38 412 / 40 000 tokens used)
  auth/middleware.py     4 201 tokens  [score 0.94]
  auth/jwt.py            3 880 tokens  [score 0.91]
  ...
Excluded (budget exceeded):
  auth/tests.py         12 300 tokens
```

---

### `/compress <prompt>`

**What it does:** Applies a cascade of lossless-then-lossy transformations to
shrink `<prompt>` while preserving semantic intent. Reports original vs.
compressed token counts and percentage saved.

**Inputs:** A prompt string or `--file <path>`.

**Outputs:** Compressed prompt text, token-count comparison, savings summary.

**Example:**

```bash
pbg compress "In order to understand the problem, please note that as
mentioned above we need to be happy to deduplicate repeated instructions
across turns in order to save tokens."
```

```
Original : 38 tokens
Compressed: 14 tokens  (-63 %)
Output   : "Deduplicate repeated instructions across turns to save tokens."
```

---

### `/recommend <task>`

**What it does:** Analyses `<task>` for complexity signals (length, code
presence, reasoning depth, multi-step logic) and recommends the cheapest
Claude model that can handle it reliably, with a brief rationale.

**Inputs:** A natural-language task description.

**Outputs:** Recommended model, complexity tier (low / medium / high),
estimated cost for a typical call, and a short rationale.

**Example:**

```bash
pbg recommend "extract the top 5 keywords from a product review"
```

```
Complexity : low
Recommended: claude-haiku-4-5
Rationale  : Keyword extraction is pattern-matching; Haiku handles it reliably
             at ~19x lower cost than Opus.
Typical cost (512 in / 128 out): $0.000922
```

---

### `/budget --daily <n>`

**What it does:** Persists a daily token limit in the local SQLite database
(`PBG_DB`, default `usage.db`). Once set, `pbg report` exits with code 1 and
prints a warning whenever cumulative daily usage exceeds the cap.

**Inputs:** `--daily N` (token limit as an integer), optional `--project <name>`
to scope the limit to a specific project.

**Outputs:** Confirmation of the stored limit; current usage vs. the new cap.

**Example:**

```bash
pbg budget set --daily 500000
pbg budget set --daily 200000 --project my-api
```

```
Daily budget set: 500 000 tokens
Today's usage   : 124 300 / 500 000 tokens (24.9 %)
```

---

### `/report [--week]`

**What it does:** Reads the usage log and prints a cost-summary table grouped
by day (default: today). Pass `--week` for the rolling 7-day view or `--month`
for the rolling 30-day view. Exits with code 1 if any period is over budget —
making it scriptable in CI.

**Inputs:** Optional `--week` or `--month` flag; optional `--project <name>`.

**Outputs:** Markdown table with date, tokens used, estimated cost, and
budget-vs-actual status indicator.

**Example:**

```bash
pbg report
pbg report --week
```

```
Date        Tokens      Cost       Budget     Status
2026-04-12  312 400     $1.24      500 000    OK
2026-04-11  487 200     $1.95      500 000    OK
2026-04-10  551 800     $2.21      500 000    OVER BUDGET ⚠
```

---

## Auto-Estimation Protocol

When Claude detects the user is about to trigger a large API call — for example
a multi-file context attach, a long system prompt paste, a complex multi-step
task, or a request that will require many tool calls — Claude **proactively
shows a 3-line cost estimate before responding**:

```
Estimated tokens: ~42 300 in / ~8 000 out
Estimated cost  : Haiku $0.034 | Sonnet $0.127 | Opus $0.636
Context fill    : 21 % of 200 000-token window
```

**Confirmation rule:** if the estimated cost exceeds **$0.05**, Claude asks:

> "This call is estimated at ~$0.13 (Sonnet). Proceed, or would you like me
> to compress the context first?"

Trigger conditions for the auto-estimate:
- Combined input context > 10 000 tokens
- System prompt alone > 4 000 tokens
- More than 3 files attached or packed
- Task involves iterative multi-turn reasoning (>5 expected turns)

Run the actual estimate at any time with `pbg estimate "<prompt>" --compare`.

---

## Compression Guidelines

When compressing prompts Claude applies these rules in order:

**Strip (safe to remove — zero information loss):**
- Filler openers: "I'd be happy to", "Certainly!", "Of course!", "Sure thing"
- Meta-commentary: "please note that", "it's worth mentioning that", "as I said"
- Back-references: "as mentioned above", "as we discussed earlier", "as noted"
- Verbose connectives: "in order to" → "to", "due to the fact that" → "because"
- Closing fluff: "I hope this helps!", "Let me know if you have questions"

**Deduplicate:**
- The same instruction appearing in multiple turns → keep the most recent one
- Repeated context blocks (e.g., the same file pasted twice) → keep one copy
- Redundant few-shot examples that illustrate identical patterns → keep the best one

**Consolidate:**
- Three or more bullet points conveying the same idea → one concise sentence
- Nested lists with single-item sub-bullets → flatten to parent bullet
- Verbose numbered steps that are really one action → merge into one step

**Never strip:**
- Code blocks (any language) — content and formatting must be preserved exactly
- Technical terms, library names, API method names, error messages
- Specific numbers, dates, version strings, thresholds, limits
- Proper nouns: product names, company names, person names
- Explicit constraints given by the user ("must", "never", "always", "only")
- Examples provided by the user to define expected output format

---

## Examples

Sample output files for each major command live in the `examples/` folder:

| File | Command illustrated |
|------|---------------------|
| `examples/estimate_output.txt` | `pbg estimate` / `--compare` output |
| `examples/compress_output.txt` | `pbg compress` before/after diff |
| `examples/pack_output.txt`     | `pbg pack` ranked-file selection |

Browse the folder at `skills/prompt-budget-guard/examples/` or run the
commands directly to see live output against your own prompts and files.
