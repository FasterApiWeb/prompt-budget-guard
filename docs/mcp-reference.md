# MCP tools reference

Transport: **`pbg serve`** (FastMCP, streamable HTTP). Default DB: **`PBG_DB`** or `usage.db`.

Unless noted, each tool (except **`log_usage_tool`**) also appends a diagnostic row to **`usage_log`** with **`surface="mcp"`** and **`metadata.mcp_tool`**.

---

## `estimate_tokens_tool`

Token + cost for one primary model plus Haiku / Sonnet / Opus sidecars.

**Input**

```ts
interface EstimateTokensToolInput {
  prompt: string;
  model?: string | null; // haiku | sonnet | opus; default PBG_MODEL or sonnet
}
```

**Output**

```ts
interface ModelEstimate {
  tokens: number;
  cost_usd: number;
  window_pct: number;
  warning_level: "ok" | "warning" | "critical";
  model: string;
}

interface EstimateTokensToolOutput {
  tokens: number;
  cost_usd: number;
  window_pct: number;
  warning_level: string;
  compare: Record<"haiku" | "sonnet" | "opus", ModelEstimate>;
}
```

**Example**

```json
// in
{ "prompt": "Return JSON only.", "model": "haiku" }

// out
{
  "tokens": 4,
  "cost_usd": 0.0000096,
  "window_pct": 0.002,
  "warning_level": "ok",
  "compare": {
    "haiku": { "tokens": 4, "cost_usd": 0.0000096, "window_pct": 0.002, "warning_level": "ok", "model": "claude-haiku-4-5" },
    "sonnet": { "tokens": 4, "cost_usd": 0.000036, "window_pct": 0.002, "warning_level": "ok", "model": "claude-sonnet-4-6" },
    "opus": { "tokens": 4, "cost_usd": 0.00018, "window_pct": 0.002, "warning_level": "ok", "model": "claude-opus-4-6" }
  }
}
```

**When to use:** Pre-flight before choosing a Claude tier. **Errors:** empty `prompt` may yield zero tokens; malformed `model` falls back to Sonnet.

---

## `pack_context_tool`

BM25-style file packing into a token budget.

**Input**

```ts
interface PackContextToolInput {
  file_paths: string[];
  budget_tokens: number; // >= 1
  query: string;
  pinned_files?: string[] | null;
}
```

**Output**

```ts
interface PackContextToolOutput {
  included: string[];
  dropped: string[];
  total_tokens: number;
  savings_pct: number;
}
```

**Example**

```json
// in
{
  "file_paths": ["./src/a.py", "./src/b.py"],
  "budget_tokens": 4000,
  "query": "error handling",
  "pinned_files": ["./src/a.py"]
}

// out
{
  "included": ["./src/a.py", "./src/b.py"],
  "dropped": [],
  "total_tokens": 1822,
  "savings_pct": 0.0
}
```

**When to use:** Shrink a repo slice for RAG or a single LLM call. **Errors:** missing files → treated as empty content / dropped by packer; **`budget_tokens < 1`** rejected by schema.

---

## `compress_prompt_tool`

Lossy compress to ~half tokens (ellipsis middle) plus cache hints from the **original** prompt.

**Input**

```ts
interface CompressPromptToolInput {
  prompt: string;
}
```

**Output**

```ts
interface CacheHintRow {
  text: string;
  tokens: number;
  type: "static_block";
}

interface CompressPromptToolOutput {
  original_tokens: number;
  compressed_tokens: number;
  savings_pct: number;
  compressed_text: string;
  cache_hints: CacheHintRow[];
}
```

**Example**

```json
// in
{ "prompt": "## Intro\nLorem ipsum dolor sit amet. " }

// out
{
  "original_tokens": 12,
  "compressed_tokens": 12,
  "savings_pct": 0.0,
  "compressed_text": "## Intro\nLorem ipsum dolor sit amet. ",
  "cache_hints": []
}
```

**When to use:** Fit an oversized system block into a smaller window. **Errors:** very short prompts may return `savings_pct: 0`.

---

## `get_spend_summary_tool`

Aggregates **`usage_log`** for a time window.

**Input**

```ts
type Period = "daily" | "weekly" | "monthly" | "all";

interface GetSpendSummaryToolInput {
  period: Period;
  project?: string | null;
  surface?: "cli" | "vscode" | "mcp" | null;
}
```

**Output**

```ts
interface SpendBucket {
  tokens: number;
  cost_usd: number;
}

interface GetSpendSummaryToolOutput {
  total_tokens: number;
  total_cost_usd: number;
  by_model: Record<string, SpendBucket>;
  by_surface: Record<string, SpendBucket>;
  by_project: Record<string, SpendBucket>;
}
```

**Example**

```json
// in
{ "period": "daily", "project": null, "surface": null }

// out
{
  "total_tokens": 12400,
  "total_cost_usd": 0.0938,
  "by_model": { "claude-sonnet-4-6": { "tokens": 12400, "cost_usd": 0.0938 } },
  "by_surface": { "cli": { "tokens": 8000, "cost_usd": 0.06 }, "mcp": { "tokens": 4400, "cost_usd": 0.0338 } },
  "by_project": { "default": { "tokens": 12400, "cost_usd": 0.0938 } }
}
```

**When to use:** Dashboards or policy checks over stored calls. **Errors:** none typical; empty DB returns zeros and empty maps.

---

## `check_budget_tool`

Reads **`budgets`** vs **`summarize`** for the same **`period`** window.

**Input**

```ts
type BudgetPeriod = "daily" | "weekly" | "monthly";

interface CheckBudgetToolInput {
  project?: string | null;
  period?: BudgetPeriod; // default "daily"
}
```

**Output**

```ts
interface CheckBudgetToolOutput {
  remaining_tokens: number;
  remaining_usd: number;
  pct_used: number;
  over_budget: boolean;
}
```

**Example**

```json
// in
{ "project": "api", "period": "daily" }

// out
{
  "remaining_tokens": 88000,
  "remaining_usd": 0.0,
  "pct_used": 12.0,
  "over_budget": false
}
```

**When to use:** Gate automation on headroom. **Errors:** **`pct_used`** is 0 when no token cap row exists.

---

## `log_usage_tool`

Inserts one **`usage_log`** row (caller-controlled **`cost_usd`**).

**Input**

```ts
interface LogUsageToolInput {
  tokens_in: number;
  tokens_out: number;
  model: string;
  cost_usd: number;
  project?: string | null;
  surface?: "cli" | "vscode" | "mcp" | null;
}
```

**Output**

```ts
interface LogUsageToolOutput {
  success: boolean;
  id: string;
}
```

**Example**

```json
// in
{
  "tokens_in": 3200,
  "tokens_out": 900,
  "model": "claude-sonnet-4-6",
  "cost_usd": 0.024,
  "project": "billing",
  "surface": "mcp"
}

// out
{ "success": true, "id": "6f3c2a10-…" }
```

**When to use:** Backfill or bridge non-instrumented clients. **Errors:** invalid **`surface`** may fail at insert; negative tokens rejected by schema.

---

## `suggest_model_tool`

Heuristic tier pick with optional max **input $/1M** filter.

**Input**

```ts
interface SuggestModelToolInput {
  task_description: string;
  max_cost_usd?: number | null; // USD per 1M input tokens ceiling
}
```

**Output**

```ts
interface SuggestModelToolOutput {
  recommended: string;
  reason: string;
  cost_estimate: { model: string; sample_tokens: number; sample_cost_usd: number };
  alternatives: { model: string; input_per_1m_usd: number }[];
}
```

**Example**

```json
// in
{ "task_description": "cheap classification of support tags", "max_cost_usd": 1.5 }

// out
{
  "recommended": "claude-haiku-4-5",
  "reason": "Selected haiku based on task heuristics and pricing.",
  "cost_estimate": { "model": "claude-haiku-4-5", "sample_tokens": 18, "sample_cost_usd": 0.0000432 },
  "alternatives": [
    { "model": "claude-sonnet-4-6", "input_per_1m_usd": 3.0 },
    { "model": "claude-opus-4-6", "input_per_1m_usd": 15.0 }
  ]
}
```

**When to use:** Quick routing hints in agents. **Errors:** empty pricing table is unlikely; **`max_cost_usd`** too low still returns cheapest available.

---

## `get_cache_hints_tool`

Anthropic-style cache breakpoint candidates.

**Input**

```ts
interface GetCacheHintsToolInput {
  prompt: string;
}
```

**Output**

```ts
interface CacheableSection {
  text: string;
  tokens: number;
  type: "static_block";
}

interface GetCacheHintsToolOutput {
  cacheable_sections: CacheableSection[];
  potential_savings_pct: number;
}
```

**Example**

```json
// in
{ "prompt": "## Section\n" + "word ".repeat(3000) }

// out
{
  "cacheable_sections": [
    { "text": "## Section\nword word …", "tokens": 2100, "type": "static_block" }
  ],
  "potential_savings_pct": 41.2
}
```

**When to use:** Insert **`cache_control`** markers on long static prefixes. **Errors:** dynamic placeholders (`{{var}}`, etc.) suppress hints.
