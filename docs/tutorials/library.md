# Tutorial — Python library

Use `prompt_budget_guard` directly from Python. Useful for agent loops, custom tools, and server-side budget gates.

## Step 1 — Install

```bash
pip install prompt-budget-guard
```

## Step 2 — Estimate

```python
from prompt_budget_guard import TokenEstimator

est = TokenEstimator()
result = est.estimate("Summarize the quarterly planning doc.", model="sonnet")
print(result.tokens, result.cost_usd, result.window_pct)
```

## Step 3 — Pack files under a budget

```python
from prompt_budget_guard import Packer

packer = Packer()
plan = packer.pack(
    files=["core/src/prompt_budget_guard/packer.py",
           "core/src/prompt_budget_guard/estimator.py"],
    budget_tokens=4000,
    query="budget enforcement",
)
for path in plan.included:
    print("keep:", path)
for path in plan.dropped:
    print("drop:", path)
```

## Step 4 — Compress

```python
from prompt_budget_guard import Compressor

c = Compressor()
before = open("docs/quickstart.md").read()
after = c.compress(before)
print(f"{len(before)} -> {len(after)} chars")
```

## Step 5 — Track spend

```python
from prompt_budget_guard import Tracker

tracker = Tracker("usage.db")
tracker.record(
    project="api",
    surface="library",
    model="claude-sonnet-4-6",
    input_tokens=1500,
    output_tokens=400,
    cost_usd=0.0102,
)
print(tracker.today_totals(project="api"))
```

## Step 6 — Pre-send budget gate

```python
from prompt_budget_guard import Tracker, TokenEstimator, BudgetExceeded

est = TokenEstimator()
tracker = Tracker("usage.db")

def send(prompt: str) -> str:
    projected = est.estimate(prompt, model="sonnet")
    if tracker.would_exceed(projected.cost_usd, project="api", period="daily"):
        raise BudgetExceeded("daily budget would be exceeded")
    # ... actually call the model here ...
    return "response"
```

## Step 7 — Plug your own tokenizer

```python
from prompt_budget_guard import TokenEstimator, Tokenizer

class HashTokenizer(Tokenizer):
    def count(self, text: str) -> int:
        return max(1, len(text) // 4)

est = TokenEstimator(tokenizer=HashTokenizer())
```

Use this for closed-source models where tiktoken doesn't apply.

Full API reference: [`core/src/prompt_budget_guard/__init__.py`](https://github.com/FasterApiWeb/prompt-budget-guard/blob/main/core/src/prompt_budget_guard/__init__.py).
