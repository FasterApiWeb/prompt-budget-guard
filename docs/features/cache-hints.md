# Cache hint planner

Claude's prompt caching can save up to **90%** on repeated system prompts — but only if you split the prompt at cache-friendly boundaries. pbg analyses your prompt and tells you exactly where to insert the cache markers.

## CLI

```bash
pbg cache-hints "$(cat system_prompt.md)" --min-repeat 3
```

Output:

```text
Suggested 2 cache boundaries:
  1. after line 14  ("## Style guide")  — 1 840 tok block, reused 12×/day
  2. after line 62  ("## Tool list")     — 960 tok block, reused 18×/day

Estimated monthly savings: 312 400 tok  ≈ $0.94
```

## MCP tool

```json
// get_cache_hints_tool
{
  "prompt": "You are an expert ...",
  "min_repeat": 3
}
```

Response includes the block offsets pbg would mark as cacheable.

## How pbg decides

pbg builds a trigram histogram of the prompt, finds contiguous blocks that appear in multiple sessions from your SQLite tracker, and ranks them by `(length × reuse_count)`. Blocks shorter than 256 tokens are never suggested — they don't earn back the cache overhead.

See the full benchmark in [Benchmarks](../benchmarks.md).
