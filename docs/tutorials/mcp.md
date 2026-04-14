# Tutorial — Claude Code (MCP)

Expose all pbg tools inside Claude Code in five minutes.

## Step 1 — Install pbg and Claude Code

```bash
curl -fsSL https://raw.githubusercontent.com/FasterApiWeb/prompt-budget-guard/main/install.sh | sh
# then install Claude Code: https://claude.ai/code
```

## Step 2 — Wire it up

```bash
pbg install --claude-code
```

This writes an MCP server entry into your Claude Code config pointing at `pbg serve`.

![Step 2 — pbg install --claude-code](../screenshots/tutorial-mcp-02-install.svg)

## Step 3 — Restart Claude Code

Close and reopen Claude Code. Open **Settings → MCP Servers** and confirm `pbg` is listed as **connected**.

![Step 3 — MCP server connected](../screenshots/tutorial-mcp-03-connected.svg)

## Step 4 — Try the nine tools

In a Claude Code chat:

> How many tokens is "write a short poem about budgets" on Sonnet?

Claude Code will call `estimate_tokens_tool` and report the token count plus cost.

Try the others:

> Pack everything under core/src into 8k tokens, focus on the packer module.

Triggers `pack_context_tool`.

> What is my today spend?

Triggers `check_budget_tool` and `get_today_report_tool`.

![Step 4 — tool calls](../screenshots/tutorial-mcp-04-tools.svg)

## Step 5 — Full tool list

| Tool                       | Purpose                                           |
| -------------------------- | ------------------------------------------------- |
| `estimate_tokens_tool`     | Pre-send token & cost estimate                    |
| `pack_context_tool`        | BM25 file packer within a budget                  |
| `compress_prompt_tool`     | Filler + dedupe compression                       |
| `check_budget_tool`        | Pass/fail budget gate                             |
| `get_today_report_tool`    | Per-project spend report                          |
| `recommend_model_tool`     | Cheapest model that fits a task profile           |
| `get_cache_hints_tool`     | Tells Claude where prompt caching helps           |
| `read_session_tool`        | Live Claude Code session stats from JSONL         |
| `summarize_history_tool`   | Rolling summary to fit older turns into budget    |

Full schemas: [MCP reference](../mcp-reference.md).
