---
name: prompt-budget-guard
description: Use when working with LLM token budgets, cost estimation, context packing, usage tracking, or the pbg CLI for Claude / Claude Code / projects.
---

# Prompt Budget Guard

## What it is

`prompt-budget-guard` estimates tokens and cost, packs files into a budget, compresses prompts, and tracks usage in SQLite. The **`pbg`** CLI exposes these flows in one place.

## Install (Claude Code / terminal)

From the repo root (or after `pip install pbg-cli` with the core library):

```bash
pip install -e "./core[dev]"
pip install -e "./cli" --no-deps
```

Ensure `pbg` is on your `PATH` (or use `python -m pbg_cli.cli`).

## Commands (quick reference)

| Command | Purpose |
|--------|---------|
| `pbg estimate "<prompt>"` | Tokens, cost, window % for one model |
| `pbg estimate "<prompt>" --compare` | Haiku / Sonnet / Opus side-by-side |
| `pbg pack FILES... --budget N --query "..."` | BM25 pack files into token budget |
| `pbg compress "<prompt>"` | Compress to default target size |
| `pbg dashboard --port 8080` | Local HTML usage dashboard |
| `pbg budget set --daily N [--project X]` | Store daily token cap |
| `pbg report [--week\|--month]` | Usage vs budget (exit 1 if over) |
| `pbg export [--csv\|--json] [--since DATE]` | Export `usage_log` |
| `pbg install [--claude-code]` | Install / verify dependencies |
| `pbg serve [--port 3000]` | Start MCP HTTP server |
| `pbg version` | CLI and library versions |

## Environment

- `PBG_DB` — SQLite path for usage / budgets (default `usage.db`).

## When to use this skill

- Before sending large prompts: run **`pbg estimate`** or **`--compare`**.
- When selecting files for an LLM: **`pbg pack`** with `--query` and `--budget`.
- When trimming context: **`pbg compress`**.
- For cost discipline: **`pbg budget set`** then **`pbg report`** (scriptable exit codes).

## Making this skill available in Claude

1. **Zip the skill folder** containing this `SKILL.md` (and optional `references/`).
2. In **Claude** (web or app): **Settings → Capabilities → Skills → Upload skill** and upload the zip.
3. In **Claude Projects**: add the same skill zip under **Project knowledge / Skills** for that project.
4. In **Claude Code**: copy `skills/prompt-budget-guard/` into your user or project skills directory per Anthropic’s Claude Code skills layout, or upload via the product’s skill UI when supported.

After upload, mention **“use the prompt-budget-guard skill”** or ask for **`pbg estimate`** / **`pbg compare`** by name so the model applies these workflows.
