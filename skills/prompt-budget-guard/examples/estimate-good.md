# Example: `/estimate` Output — Gold Standard

This file shows what a complete `pbg estimate` run looks like for a realistic
800-token system prompt. Claude uses this as the reference pattern when
producing inline estimates or answering `/estimate` commands.

---

## Command

```bash
pbg estimate "$(cat system_prompt.txt)" --compare
```

---

## Input

**File:** `system_prompt.txt`  
**Content excerpt:** *(truncated — full text is the 800-token system prompt below)*

```
You are a senior Python engineer and code reviewer for a FastAPI REST API
project. Your responsibilities include code review, architecture guidance,
security audits, and pair-programming support. The codebase uses Python 3.12,
FastAPI 0.111, SQLAlchemy 2.x (async), Pydantic v2, Alembic, Redis (for
caching and rate-limiting), Celery (for background tasks), and pytest with
httpx for testing. All endpoints must be async. Authentication is JWT-based
using python-jose. Follow PEP 8, write docstrings on every function, add type
annotations to all parameters and return values. ...
```

*(Full prompt: 800 tokens)*

---

## Full CLI Output

```
pbg v0.1.0  ·  token counter: tiktoken cl100k_base  ·  pricing: 2026-04

─────────────────────────────────────────────────────────────────────────────
 TOKEN COUNT
─────────────────────────────────────────────────────────────────────────────
 Input tokens   :   800
 Expected output:  ~320   (pbg default heuristic: 0.4 × input)
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 COST TABLE   (USD, per-call estimate)
─────────────────────────────────────────────────────────────────────────────
 Model           Input $/call   Output $/call   Total $/call   Window used
 ─────────────────────────────────────────────────────────────────────────
 Haiku 4.5        $0.000640      $0.001280       $0.001920       0.40 %
 Sonnet 4.6       $0.002400      $0.004800       $0.007200       0.40 %
 Opus 4.6         $0.012000      $0.024000       $0.036000       0.40 %
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 CHEAPEST RECOMMENDATION
─────────────────────────────────────────────────────────────────────────────
 → claude-haiku-4-5   ($0.001920 / call)
   Haiku is 3.75× cheaper than Sonnet and 18.75× cheaper than Opus for this
   prompt size. Use Haiku unless the task requires multi-step reasoning or
   long-form code generation (switch to Sonnet) or deep research synthesis
   (switch to Opus).
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 CACHE HINT
─────────────────────────────────────────────────────────────────────────────
 ⚠  This prompt is 800 tokens — below the 1,024-token minimum cacheable block.
    Prompt caching is not active.

    To unlock caching: add ~224 tokens of stable context (project rules,
    style guide, or a static few-shot example) to reach 1,024 tokens.

    At 1,024+ tokens the cache-read rate for Haiku drops to $0.08/1M
    (vs $0.80/1M uncached input) — a 90 % saving on every repeated call.

    At your current 800-token size, 1 000 repeated calls cost:
      Uncached input  →  $0.64   (800 × $0.80/1M)
      Cached input    →  $0.064  (800 × $0.08/1M)  [after crossing threshold]
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 WINDOW FILL
─────────────────────────────────────────────────────────────────────────────
 800 / 200 000 tokens used  ░░░░░░░░░░░░░░░░░░░░  0.40 %   ✓ Normal
─────────────────────────────────────────────────────────────────────────────
```

---

## 3-Line Summary Block

Claude emits this block inline (before responding to large requests):

```
Estimated tokens: ~800 in / ~320 out
Estimated cost  : Haiku $0.002 | Sonnet $0.007 | Opus $0.036
Context fill    : 0.40 % of 200 000-token window
```

---

## Key Numbers (for pattern-matching)

| Field | Value |
|---|---|
| Input tokens | 800 |
| Expected output tokens | 320 |
| Haiku input rate | $0.80 / 1M → $0.000640 |
| Sonnet input rate | $3.00 / 1M → $0.002400 |
| Opus input rate | $15.00 / 1M → $0.012000 |
| Haiku total / call | $0.001920 |
| Sonnet total / call | $0.007200 |
| Opus total / call | $0.036000 |
| Window fill | 0.40 % (Normal — no warning) |
| Cache status | Not eligible (800 < 1 024 minimum) |
| Cache threshold gap | +224 tokens needed |
| Cheapest model | claude-haiku-4-5 |

---

## What Makes This Output "Good"

1. **Exact token count** — not a vague range; pbg counts with tiktoken.
2. **Per-call cost split** — input and output shown separately so the user
   can reason about output-heavy vs input-heavy workloads.
3. **Ratio context** — "3.75× cheaper" grounds the number in a decision.
4. **Cache hint is actionable** — tells the user *how many tokens to add*,
   not just "caching is unavailable".
5. **3-line summary** — copy-pasteable block matches the Auto-Estimation
   Protocol format in SKILL.md.
6. **Window fill** includes signal tier (Normal / Caution / High / Critical).
