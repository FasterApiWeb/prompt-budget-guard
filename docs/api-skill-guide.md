# Using the pbg skill in Claude API calls

The `prompt-budget-guard` skill is designed for Claude Code, but its token-estimation
and compression logic is useful in any Python application that calls the Anthropic API
directly.  This guide covers three integration patterns — from a two-line quick hack to
a production-grade pre-send hook — and ends with a meta-trick: using the skill to
compress the skill injection itself.

---

## Pattern 1 — System prompt injection

**Best for:** one-off scripts, notebooks, quick integrations.

Read `SKILL.md` from disk and prepend it to the system prompt.  Every call carries the
full skill context; no extra tooling required.

### Cost overhead

`SKILL.md` is approximately 300 tokens.  At Sonnet 4.6 input pricing ($3.00 / 1 M tokens)
that is **~$0.0009 per call**.  For a low-volume script this is negligible; at high call
rates use Pattern 2 or compress the skill text first (see the meta-example below).

### Code

```python
import anthropic
from pathlib import Path

# Read the skill definition once at import time.
SKILL_TEXT = Path("~/.claude/skills/prompt-budget-guard/SKILL.md").expanduser().read_text()

client = anthropic.Anthropic()


def call_with_pbg(user_prompt: str, model: str = "claude-sonnet-4-6") -> str:
    """Send a message with the pbg skill injected into the system prompt."""
    response = client.messages.create(
        model=model,
        max_tokens=1024,
        system=SKILL_TEXT,          # pbg skill in context — ~300 tokens overhead
        messages=[{"role": "user", "content": user_prompt}],
    )
    return response.content[0].text


if __name__ == "__main__":
    reply = call_with_pbg("Estimate the cost of sending a 5 000-token prompt to Opus 4.6.")
    print(reply)
```

### When to use

- Quick prototypes or one-off analysis scripts.
- Situations where installing a package is inconvenient (Colab, Replit, etc.).
- Any scenario where 300 extra input tokens per call is acceptable.

---

## Pattern 2 — Agent Skills API (native, beta)

**Best for:** production applications that make many calls; the skill is loaded once by
the platform rather than injected into every request.

The Anthropic Agent Skills API (beta) lets you reference a published skill by ID in the
container config.  The platform resolves the skill definition server-side, so it does
**not** count against your per-call input-token budget in the same way as Pattern 1.

### Cost overhead

Near zero per call.  The skill definition is cached by the platform after the first
resolution; only the task-specific tokens are billed on subsequent calls.

### Code

```python
import anthropic

client = anthropic.Anthropic()


def call_with_skill_api(user_prompt: str, model: str = "claude-sonnet-4-6") -> str:
    """Call Claude with the pbg skill loaded natively via the Agent Skills API."""
    response = client.beta.messages.create(
        model=model,
        max_tokens=1024,
        messages=[{"role": "user", "content": user_prompt}],
        # Reference the published skill by its registry ID.
        container={
            "type": "sandbox",
            "skill_id": "prompt-budget-guard",   # resolved by the Anthropic platform
        },
        betas=["code-execution-2025-08-25"],      # enables the Agent Skills runtime
    )
    return response.content[0].text


if __name__ == "__main__":
    reply = call_with_skill_api(
        "Pack the files src/**/*.py into a 40 000-token budget, "
        "ranked by relevance to 'authentication middleware'."
    )
    print(reply)
```

### When to use

- Production services making dozens or hundreds of calls per hour.
- Multi-tenant applications where you want consistent skill behaviour across all users.
- Anywhere you want the Anthropic platform to manage skill versioning and updates.

> **Beta note:** the Agent Skills container API requires the
> `code-execution-2025-08-25` beta header and may change before GA.  Pin a
> specific `skill_id` version (e.g. `prompt-budget-guard@1.0.0`) for stability.

---

## Pattern 3 — Pre-send estimation hook

**Best for:** any wrapper that must enforce a cost ceiling before a call goes out.

Wrap the Anthropic client in an `estimate_before_send` function that:

1. Counts tokens locally (no API call).
2. Converts the token count to USD using live pricing.
3. Raises `BudgetExceededError` if the estimate exceeds `budget_usd`.
4. Otherwise calls the API and returns `(response, actual_cost)`.

### Cost overhead

Token counting uses `tiktoken` locally — zero API calls, < 1 ms for typical prompts.

### Code

```python
from __future__ import annotations

import anthropic
from prompt_budget_guard import BudgetExceededError, TokenEstimator
from prompt_budget_guard.estimator import get_pricing


def estimate_before_send(
    prompt: str,
    model: str,
    budget_usd: float,
) -> tuple[anthropic.types.Message, float]:
    """Estimate cost before sending; raise BudgetExceededError if over budget.

    Args:
        prompt:     The user message text (system prompt is extra if present).
        model:      Anthropic model ID, e.g. "claude-sonnet-4-6".
        budget_usd: Hard cap in USD.  Raises if the estimate exceeds this value.

    Returns:
        (response, actual_cost_usd) tuple on success.

    Raises:
        BudgetExceededError: if the pre-send estimate is over budget.
    """
    estimator = TokenEstimator(model=model)
    estimate = estimator.estimate(prompt, model)

    if estimate.cost_usd > budget_usd:
        raise BudgetExceededError(estimate, budget=int(budget_usd * 1_000_000))

    client = anthropic.Anthropic()
    response = client.messages.create(
        model=model,
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
    )

    # Compute the actual cost from the usage counters returned by the API.
    pricing = get_pricing()
    costs = pricing.get(model) or pricing.get("sonnet", {"in": 3.0, "out": 15.0})
    usage = response.usage
    actual_cost = (
        usage.input_tokens / 1_000_000 * costs["in"]
        + usage.output_tokens / 1_000_000 * costs["out"]
    )

    return response, round(actual_cost, 8)


# ---------------------------------------------------------------------------
# Example usage with full error handling
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    MODEL = "claude-sonnet-4-6"
    BUDGET = 0.01  # $0.01 hard cap per call

    short_prompt = "Summarise the concept of prompt compression in two sentences."
    long_prompt = "x " * 50_000  # ~50 000 tokens — will trip the budget guard

    # --- Happy path ---
    try:
        response, cost = estimate_before_send(short_prompt, MODEL, BUDGET)
        print(f"Reply  : {response.content[0].text}")
        print(f"Cost   : ${cost:.6f}")
    except BudgetExceededError as exc:
        print(f"Blocked: {exc}")

    print()

    # --- Over-budget path ---
    try:
        response, cost = estimate_before_send(long_prompt, MODEL, BUDGET)
    except BudgetExceededError as exc:
        # exc.estimate carries the full EstimationResult for logging / alerting.
        est = exc.estimate
        print(f"Blocked: {exc}")
        print(f"  tokens    : {est.token_count:,}")
        print(f"  est. cost : ${est.cost_usd:.4f}")
        print(f"  window    : {est.window_pct:.1f}% full")
```

### When to use

- Any application with a hard per-call or daily cost ceiling.
- Preprocessing pipelines that may accidentally build very large prompts.
- CI jobs or batch scripts where runaway token use should abort early.

---

## Meta-example: compressing the skill injection with pbg itself

Pattern 1 adds ~300 tokens of skill text to every system prompt.  If you make
thousands of calls per day those tokens add up.  You can use pbg's own compression
logic to shrink the injected SKILL.md before the first call, cutting the overhead by
roughly 40–60 %.

```python
from pathlib import Path

import anthropic
from prompt_budget_guard import PromptCompressor, TokenEstimator

# ---- One-time setup (run once at process start) ----

_raw_skill = Path("~/.claude/skills/prompt-budget-guard/SKILL.md").expanduser().read_text()

compressor = PromptCompressor()
_compressed = compressor.compress(_raw_skill)
SKILL_TEXT = _compressed.text   # ~40-60 % fewer tokens than the original

estimator = TokenEstimator(model="claude-sonnet-4-6")
raw_tokens = estimator.count_tokens(_raw_skill)
compressed_tokens = estimator.count_tokens(SKILL_TEXT)
print(
    f"Skill injection: {raw_tokens} → {compressed_tokens} tokens "
    f"({100 - compressed_tokens * 100 // raw_tokens}% saved)"
)

# ---- Normal usage ----

client = anthropic.Anthropic()


def call_with_compressed_pbg(user_prompt: str, model: str = "claude-sonnet-4-6") -> str:
    """System prompt injection with the skill text pre-compressed."""
    response = client.messages.create(
        model=model,
        max_tokens=1024,
        system=SKILL_TEXT,      # compressed — significantly fewer tokens
        messages=[{"role": "user", "content": user_prompt}],
    )
    return response.content[0].text
```

> **Tip:** Combine this with Pattern 3 to get both compression savings *and*
> a hard budget ceiling in a single wrapper.

---

## Pattern comparison

| | Pattern 1 | Pattern 2 | Pattern 3 |
|---|---|---|---|
| **Setup effort** | None | Beta access required | `pip install prompt-budget-guard` |
| **Token overhead / call** | ~300 tokens | ~0 (server-side) | 0 (local count only) |
| **Hard budget enforcement** | No | No | Yes — raises before the call |
| **Skill versioning** | Manual (you update the file) | Automatic (platform-managed) | Manual |
| **Works offline / air-gapped** | Yes | No | Yes (estimation only) |
| **Best for** | Scripts, notebooks | Production APIs | Cost-guarded pipelines |

---

## Combining patterns

For production use, combine Pattern 1 (compressed injection) with Pattern 3
(pre-send estimation) to get skill capabilities, lower overhead, and a hard budget
ceiling in one wrapper:

```python
from pathlib import Path

import anthropic
from prompt_budget_guard import BudgetExceededError, PromptCompressor, TokenEstimator
from prompt_budget_guard.estimator import get_pricing

# Compress once at startup.
_raw = Path("~/.claude/skills/prompt-budget-guard/SKILL.md").expanduser().read_text()
SKILL_TEXT = PromptCompressor().compress(_raw).text

client = anthropic.Anthropic()


def pbg_call(
    user_prompt: str,
    *,
    model: str = "claude-sonnet-4-6",
    budget_usd: float = 0.05,
) -> tuple[str, float]:
    """pbg-aware call: compressed skill injection + pre-send budget guard.

    Returns:
        (reply_text, actual_cost_usd)

    Raises:
        BudgetExceededError: if the pre-send estimate exceeds budget_usd.
    """
    full_prompt = SKILL_TEXT + "\n\n" + user_prompt
    estimator = TokenEstimator(model=model)
    estimate = estimator.estimate(full_prompt, model)

    if estimate.cost_usd > budget_usd:
        raise BudgetExceededError(estimate, budget=int(budget_usd * 1_000_000))

    response = client.messages.create(
        model=model,
        max_tokens=1024,
        system=SKILL_TEXT,
        messages=[{"role": "user", "content": user_prompt}],
    )

    pricing = get_pricing()
    costs = pricing.get(model) or pricing.get("sonnet", {"in": 3.0, "out": 15.0})
    usage = response.usage
    actual_cost = round(
        usage.input_tokens / 1_000_000 * costs["in"]
        + usage.output_tokens / 1_000_000 * costs["out"],
        8,
    )

    return response.content[0].text, actual_cost
```
