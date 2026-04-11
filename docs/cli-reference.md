# CLI reference (`pbg`)

All commands read optional env **`PBG_DB`** (default `usage.db`). Arguments in `[]` are optional; `|` means choice.

Exit codes:

| Code | Meaning |
|---:|---|
| **0** | Success |
| **1** | `report` exceeded daily token budget (human mode only); other unexpected failures |
| **2** | Click usage error (bad flags, missing args) |

---

## `pbg estimate`

**Syntax:** `pbg estimate [PROMPT] [--model haiku|sonnet|opus] [--compare] [--json] [--dry-run]`

Estimates token count and USD cost for **PROMPT** using bundled pricing. If **PROMPT** is omitted and stdin is not a TTY, text is read from stdin.

**Options (defaults):**

| Flag | Type | Default |
|------|------|---------|
| `--model` | enum | `sonnet` |
| `--compare` | flag | off |
| `--json` | flag | off |
| `--dry-run` | flag | off (no-op for output today) |

**Example 1 — human**

```text
$ pbg estimate "Ship the hotfix." --model haiku
model=claude-haiku-4-5  tokens=5  encoding=cl100k_base
cost (est.)=$0.0000  context=200000
░░░░░░░░░░░░░░░░░░░░░░░░ 0.0%
```

**Example 2 — JSON**

```text
$ pbg estimate "Ship the hotfix." --json --model opus
{
  "tokens": 5,
  "cost_usd": 0.0001125,
  "window_pct": 0.0025,
  "warning_level": "ok",
  "model": "claude-opus-4-6",
  "context_limit": 200000
}
```

**Example 3 — compare table**

```text
$ pbg estimate "Classify: urgent vs not." --compare
╭──────────── Model comparison (same prompt) ────────────╮
│ Model   │ Tokens │ Cost (est.) │ Window                 │
│ Haiku   │     12 │     $0.0000 │ ░░░░░░░░░░░░░░░░░░░░ … │
│ Sonnet  │     12 │     $0.0000 │ …                      │
│ Opus    │     12 │     $0.0001 │ …                      │
╰──────────────────────────────────────────────────────────╯
```

**Exit:** `0` or `2` if no prompt provided.

---

## `pbg pack`

**Syntax:** `pbg pack [FILES...] --budget INT [--query STR] [--pin PATH]... [--model haiku|sonnet|opus]`

Packs existing **FILES** (and optional **--pin**) into **--budget** tokens using BM25-style relevance when **--query** is non-empty (otherwise file names feed the query).

**Options:**

| Flag | Type | Default |
|------|------|---------|
| `--budget` | int | *required* |
| `--query` | str | `""` |
| `--pin` | path (repeatable) | none |
| `--model` | enum | `sonnet` |

**Example 1**

```text
$ pbg pack app/views.py app/models.py --budget 6000 --query "invoice totals"
app/models.py
app/views.py
```

**Example 2 — pin**

```text
$ pbg pack src/*.py --budget 12000 --query "auth" --pin src/auth/constants.py
src/auth/constants.py
src/auth/session.py
```

**Example 3 — error**

```text
$ pbg pack --budget 1000
UsageError: Provide FILES and/or --pin.
```

**Exit:** `0` or `2`.

---

## `pbg compress`

**Syntax:** `pbg compress [PROMPT] [--show-diff] [--target-tokens INT]`

Compresses **PROMPT** toward **~half** input tokens by default (or **--target-tokens**). Reads stdin when non-TTY and prompt empty.

**Options:**

| Flag | Type | Default |
|------|------|---------|
| `--show-diff` | flag | off |
| `--target-tokens` | int | `max(256, tokens//2)` |

**Example 1**

```text
$ pbg compress "Long prose " * 200 | head -c 120
Long prose Long prose Long prose … [ … ] … Long prose Long pro
```

**Example 2 — diff**

```text
$ pbg compress "line a\nline b\nline c" --show-diff
--- before
+++ after
@@ -1,3 +1,1 @@
-line a
-line b
-line c
+line a … line c
```

**Example 3**

```text
$ pbg compress ""
UsageError: Provide PROMPT or pipe on stdin.
```

**Exit:** `0` or `2`.

---

## `pbg dashboard`

**Syntax:** `pbg dashboard [--data-dir PATH] [--port INT] [--no-serve] [--no-open]`

Writes `dashboard_data.json` and `dashboard.html` under **--data-dir**. Serves them on **--port** unless **--no-serve**.

**Options:**

| Flag | Type | Default |
|------|------|---------|
| `--data-dir` | path | `.` |
| `--port` | int | `8080` |
| `--no-serve` | flag | off |
| `--no-open` | flag | off |

**Example 1**

```text
$ pbg dashboard --data-dir ./dist --no-serve
Wrote dist/dashboard_data.json and dist/dashboard.html
Open dashboard.html via a local server (same folder) so Chart.js can fetch JSON.
```

**Example 2 — serve**

```text
$ pbg dashboard --port 9090
Wrote .../dashboard_data.json and .../dashboard.html
Serving http://127.0.0.1:9090/ (Ctrl+C to stop)
```

**Exit:** `0` (Ctrl+C ends server cleanly).

---

## `pbg budget set`

**Syntax:** `pbg budget set --daily INT [--project STR]`

Upserts SQLite **`budgets`** row for period `daily`.

**Options:**

| Flag | Type | Default |
|------|------|---------|
| `--daily` | int | *required* |
| `--project` | str | `default` |

**Example 1**

```text
$ pbg budget set --daily 500000 --project mobile
Set daily token budget for project 'mobile': 500000
```

**Example 2**

```text
$ pbg budget set --daily 0 --project mobile
Set daily token budget for project 'mobile': 0
```

**Exit:** `0`.

---

## `pbg budget check`

**Syntax:** `pbg budget check [--project STR] [--json]`

Shows token usage since **UTC midnight today** vs daily cap.

**Options:**

| Flag | Type | Default |
|------|------|---------|
| `--project` | str | `default` |
| `--json` | flag | off |

**Example 1**

```text
$ pbg budget check --project api
project=api  used=120430 / 200000 tok  (60.2%)  over_budget=False
```

**Example 2 — JSON**

```text
$ pbg budget check --json | jq .pct_used
72.4
```

**Example 3**

```text
$ pbg budget check
project=default  used=0 / 0 tok  (0.0%)  over_budget=False
```

**Exit:** `0`.

---

## `pbg report`

**Syntax:** `pbg report [--week|--month|--today] [--project STR] [--by-surface] [--json]`

Aggregates **`usage_log`**. At most one of **`--week`**, **`--month`**, **`--today`**. Human mode exits **`1`** if daily token budget exceeded.

**Options:**

| Flag | Type | Default |
|------|------|---------|
| `--week` / `--month` / `--today` | mutually exclusive | none (all time) |
| `--project` | str | all projects in aggregate |
| `--by-surface` | flag | off |
| `--json` | flag | off (cannot combine with `--by-surface`) |

**Example 1**

```text
$ pbg report --today --project default
records=8  tokens=21440  cost=$0.17
period: 2026-04-11 00:00:00+00:00 → 2026-04-11 18:22:11.123456+00:00
daily budget: 50000 tokens  used: 21440
```

**Example 2 — JSON**

```text
$ pbg report --today --json
{
  "project": "default",
  "since": "2026-04-11T00:00:00+00:00",
  "spend_usd": 0.1682,
  "tokens": 21440,
  "records": 8,
  "daily_token_budget": 50000,
  "daily_limit_usd": 0.0,
  "has_daily_budget": true,
  "over_daily_token_budget": false
}
```

**Example 3 — over budget**

```text
$ pbg report --today
...
Over daily token budget.
$ echo $?
1
```

**Exit:** `0`, `1` (over daily token cap, non-JSON), or `2`.

---

## `pbg export`

**Syntax:** `pbg export [--csv|--json] [--since YYYY-MM-DD]`

Dumps **`usage_log`**. Default is CSV if no format flag.

**Options:**

| Flag | Type | Default |
|------|------|---------|
| `--csv` / `--json` | mutually exclusive | CSV |
| `--since` | date | none |

**Example 1**

```text
$ pbg export --since 2026-04-01 | head -3
id,ts,model,project,tokens_in,tokens_out,cost_usd,surface
a1b2...,2026-04-02T10:00:00+00:00,gpt-4o,default,1200,400,0.0042,cli
```

**Example 2 — JSON**

```text
$ pbg export --json --since 2026-04-10 | jq length
3
```

**Example 3**

```text
$ pbg export --csv --json
UsageError: Choose one of --csv or --json.
```

**Exit:** `0` or `2`.

---

## `pbg install`

**Syntax:** `pbg install [--claude-code] [--vscode] [--all] [--dry-run]`

Installs Python deps (`anthropic`, `tiktoken`, `fastmcp`, `rich`, `click`) and editable **`core`** / **`mcp`** when run from the repo. **`--claude-code`** writes Claude **`mcpServers`** entry for `pbg serve`. **`--vscode`** installs `vscode-extension/prompt-budget-guard.vsix` if present.

**Options:**

| Flag | Meaning |
|------|---------|
| `--claude-code` | MCP JSON + message to restart Claude Code |
| `--vscode` | `code` / `code-insiders --install-extension` |
| `--all` | both |
| `--dry-run` | print only |

**Example 1**

```text
$ pbg install --dry-run --all
Would run: python -m pip install anthropic tiktoken fastmcp rich click
Would ensure MCP config at ~/.config/claude/mcp.json
Would set entry: { "prompt-budget-guard": { "command": "pbg", "args": ["serve"] } }
MCP configured. Restart Claude Code. (dry-run)
Would run: code --install-extension /repo/vscode-extension/prompt-budget-guard.vsix
```

**Example 2**

```text
$ pbg install --claude-code
Wrote MCP server entry to ~/.config/claude/mcp.json
MCP configured. Restart Claude Code.
```

**Exit:** `0` (subprocess failures surface as exceptions / non-zero).

---

## `pbg serve`

**Syntax:** `pbg serve [--port INT]`

Starts FastMCP HTTP server (`pbg_mcp`).

**Options:**

| Flag | Default |
|------|---------|
| `--port` | `3000` |

**Example**

```text
$ pbg serve --port 3000
# HTTP MCP listening on 0.0.0.0:3000
```

**Exit:** runs until interrupted (`0` on SIGINT).

---

## `pbg version`

**Syntax:** `pbg version`

Prints **`pbg`** and **`prompt_budget_guard`** versions.

**Example**

```text
$ pbg version
pbg 0.2.0  |  prompt-budget-guard 0.1.0
```

**Exit:** `0`.

---

## Scripting with `pbg`

### JSON in CI

Use **`--json`** on **`estimate`**, **`budget check`**, and **`report --today`** (and **`export --json`**) so downstream steps parse stdout without Rich markup.

### Fail if estimated cost > $0.50

```bash
cost=$(pbg estimate "$PROMPT" --json --model sonnet | jq .cost_usd)
awk -v c="$cost" 'BEGIN{exit !(c+0 > 0.50)}' || { echo "Cost cap exceeded"; exit 1; }
```

### Gate deploy on token budget

```bash
pbg report --today --json | jq -e '.over_daily_token_budget == false' >/dev/null || exit 1
```

Human **`pbg report --today`** (without **`--json`**) already exits **`1`** when over the daily **token** budget.
