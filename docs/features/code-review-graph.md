# Code-review graph

Inspired by [tirth8205/code-review-graph](https://github.com/tirth8205/code-review-graph), pbg ships a **graph-based code review** planner that turns a PR diff into a dependency graph, then asks the model to review the nodes in dependency order — so each file is reviewed with full context of its callers, without blowing the context window.

## Why a graph?

File-by-file review is cheap but misses cross-file bugs. "Dump everything in one prompt" catches them but costs a fortune and often exceeds the context window.

The graph approach:

1. Parse the diff and build a **symbol graph** (function / class / module edges).
2. Topologically sort it.
3. For each node, pbg asks `pbg pack` to gather that node + its direct callers within a fixed budget.
4. Claude reviews the packed slice and emits structured comments tied back to line numbers.
5. Comments are deduplicated across nodes (if the same issue shows up in three files, it's reported once).

## CLI

```bash
# Review a PR diff against main
pbg review --base main --budget-per-node 4000 --model sonnet

# Review a specific set of files
pbg review src/auth/ --query "token rotation safety" --model haiku

# Emit GitHub review comments JSON (for CI)
pbg review --base main --output github --out review.json
```

Output (abridged):

```json
{
  "summary": "3 high-severity findings across 7 files",
  "findings": [
    {
      "file": "src/auth/session.py",
      "line": 142,
      "severity": "high",
      "message": "Refresh token is logged before hashing — PII leak.",
      "supporting_nodes": ["src/auth/jwt.py:sign_refresh"]
    }
  ],
  "tokens_used": 18420,
  "cost_usd": 0.071
}
```

## MCP tool

```json
// review_graph_tool
{
  "base_ref": "main",
  "budget_per_node": 4000,
  "model": "sonnet"
}
```

Claude Code calls this once per PR and inlines the findings into the chat.

## VS Code

- Command palette → **pbg: Review this PR with graph**.
- Inline diagnostics appear in the **Problems** panel with the same severity as `eslint` / `ruff`.
- Hovering a diagnostic shows the supporting nodes (e.g. "also referenced by `src/auth/jwt.py:sign_refresh`").

![Graph review in VS Code](../screenshots/feature-graph-vscode.svg)

## Cost model

Graph review is **budget-bounded** by design. `--budget-per-node` multiplied by the number of nodes gives a hard ceiling.

| PR size | Nodes | Budget/node | Total tokens | Est. cost (Sonnet) |
| ------: | ----: | ----------: | -----------: | -----------------: |
| 5 files | 8     | 4 000       | 32 000       | $0.12              |
| 20 files | 30   | 4 000       | 120 000      | $0.45              |
| 50 files | 70   | 3 000       | 210 000      | $0.79              |

You can tune `--budget-per-node` down until `pbg review` fits inside your per-PR budget, or pipe through `pbg compress` for extra savings on noisy diffs.

## Compared to code-review-graph (upstream)

| Aspect                 | code-review-graph | pbg review                            |
| ---------------------- | ----------------- | ------------------------------------- |
| Graph construction     | yes               | yes                                   |
| Topological review     | yes               | yes                                   |
| Budget enforcement     | no                | yes (per-node and global)             |
| Cost tracking          | partial           | yes — rolls into `pbg report`         |
| GitHub reviews output  | yes               | yes                                   |
| VS Code inline         | no                | yes                                   |
| CI exit codes          | partial           | yes — fails when severity ≥ high      |

Use upstream `code-review-graph` for a pure review tool. Use `pbg review` when you want the same capability inside your existing pbg budget, tracker, and editor tooling.
