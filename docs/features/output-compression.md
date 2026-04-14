# Output-shape compression (caveman-style)

Inspired by [JuliusBrussee/caveman](https://github.com/JuliusBrussee/caveman), pbg ships an **output shaping** layer that instructs Claude to return shorter, more direct answers. Where `pbg compress` shrinks your **input**, `pbg caveman` shrinks the **output** — and the two compose for maximum savings.

## How it works

1. pbg loads a small, well-tested system suffix (≈120 tokens) that forbids filler openings ("Certainly!", "I'd be happy to"), banned phrases ("Let me know if you need anything else"), and restates concise output contracts.
2. At send time, pbg merges the suffix into your system prompt.
3. At response time, pbg re-scores the output and optionally re-prompts once with "shorter" if it exceeds a target length budget.

The default style profile trims 25–45% of output tokens on free-form prose, 0% on code blocks.

## CLI

```bash
# One-shot: wrap a model call with the caveman shaper
pbg caveman "Explain how JWT refresh rotation works" --model sonnet

# Apply to stdin → stdout (great for piping)
cat long_question.txt | pbg caveman --model haiku --max-out 400

# Compose with input compression:
pbg compress "$(cat input.md)" | pbg caveman --model sonnet --max-out 500
```

Exit codes:

| Code | Meaning                                                   |
| ---: | --------------------------------------------------------- |
| 0    | Response returned within budget                           |
| 2    | Budget exceeded even after retry — stdout has best-effort |
| 3    | API error (printed to stderr)                             |

## MCP tool

```json
// caveman_wrap_tool
{
  "prompt": "Explain JWT refresh rotation",
  "model": "sonnet",
  "max_out_tokens": 400,
  "style": "terse"   // "terse" | "direct" | "bullet"
}
```

Output:

```json
{
  "input_tokens": 37,
  "output_tokens": 312,
  "cost_usd": 0.00471,
  "savings_pct_vs_default": 41.2,
  "text": "JWT refresh rotation …"
}
```

## VS Code

Right-click a prompt string → **pbg: Caveman this prompt**. The gutter cost column gains a second bubble showing the *output* cost, not just input.

![Caveman VS Code action](../screenshots/feature-caveman-vscode.svg)

## Style profiles

| Profile  | Behaviour                                                       | Typical save |
| -------- | --------------------------------------------------------------- | ------------ |
| `terse`  | Drops all pleasantries; short declarative sentences             | 35–45%       |
| `direct` | Keeps structure but strips hedging / filler                     | 20–30%       |
| `bullet` | Forces bullet-list output; caps each bullet at 12 words         | 40–55%       |

## Safety

- Never applied to prompts that contain `application/json` schemas.
- Never applied when the user already set `max_tokens` lower than the style target.
- Every call is logged with `surface="caveman"` so `pbg report` can attribute savings.

## Compared to caveman (upstream)

| Aspect                     | caveman            | pbg caveman                                    |
| -------------------------- | ------------------ | ---------------------------------------------- |
| Style forcing              | yes                | yes (terse / direct / bullet)                  |
| Cost tracking              | no                 | yes — rolls into `pbg report`                  |
| Budget enforcement         | no                 | yes — fails CI when over budget                |
| Input compression          | no                 | yes — via `pbg compress`                       |
| File packer                | no                 | yes — via `pbg pack`                           |
| Works with pbg tracker     | no                 | yes                                            |

Use the upstream `caveman` tool standalone if you only want output trimming. Use `pbg caveman` when you want it wired into the same budget, tracker, and dashboards as everything else.
