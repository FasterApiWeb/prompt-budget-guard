# Model Limits Reference

Specifications for all Claude models supported by `prompt-budget-guard`.
Cache pricing is in `pricing.toml`; this file covers structural limits.

---

## Context & Output Limits

| Model | Context Window | Max Output Tokens | Cache Min Block | Cache TTL (default) | Cache TTL (extended) |
|---|---|---|---|---|---|
| Claude Haiku 4.5 | 200,000 tokens | 8,192 tokens | 1,024 tokens | 5 minutes | 1 hour |
| Claude Sonnet 4.6 | 200,000 tokens | 64,000 tokens¹ | 1,024 tokens | 5 minutes | 1 hour |
| Claude Opus 4.6 | 200,000 tokens | 32,000 tokens | 1,024 tokens | 5 minutes | 1 hour |

¹ 64 000-token output requires extended thinking to be enabled; standard max output is 8,192 tokens.

---

## Cache Rules

| Rule | Value |
|---|---|
| Minimum cacheable block | 1,024 tokens |
| Default TTL | 5 minutes |
| Extended TTL (opt-in) | 1 hour |
| Cache write surcharge | 125 % of input price |
| Cache read discount | 10 % of input price |
| Models with cache support | All three Claude 4.x models above |

**How to request extended TTL:** pass `"cache_control": {"type": "ephemeral", "ttl": 3600}` in the
`system` or `user` content block. Extended TTL is billed at the same cache-write rate but persists
across calls for up to one hour from the most recent use.

---

## Recommended Use Cases

| Model | Complexity Tier | Best For |
|---|---|---|
| **Claude Haiku 4.5** | Low | Classification, keyword extraction, entity tagging, short Q&A, formatting transformations, retrieval re-ranking. Highest throughput, lowest cost; ideal for batch jobs and high-QPS APIs. |
| **Claude Sonnet 4.6** | Medium | Code generation and review, summarisation, multi-step reasoning, tool-use agents, RAG pipelines, customer-facing chat. Best price-to-capability ratio for production workloads. |
| **Claude Opus 4.6** | High | Research synthesis, long-horizon planning, complex multi-agent orchestration, adversarial red-teaming, tasks requiring deep domain expertise or extended thinking. Reserve for tasks where output quality justifies 5× the Sonnet cost. |

---

## Window Usage Thresholds

`pbg estimate` flags these fill percentages:

| Fill % | Signal | Default Action |
|---|---|---|
| 0 – 50 % | Normal | No warning |
| 51 – 80 % | Caution | Print advisory |
| 81 – 95 % | High | Suggest compression or file pruning |
| > 95 % | Critical | Block and require explicit override |

---

## Token Counting Notes

- `pbg` uses the `tiktoken` `cl100k_base` vocabulary as a fast approximation;
  actual Claude token counts may differ by ±2–5 %.
- Code, JSON, and markdown tables tokenise more densely than prose — budget
  an extra 10 % for structured data.
- Prompt-cache hit/miss status is not knowable before the API call; `pbg`
  reports both the cold (no-cache) and warm (cache-hit) cost estimates.
