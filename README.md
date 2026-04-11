# Prompt Budget Guard

**The token cost layer that travels with you.**

Estimate tokens and dollars before you send, pack files into a budget, track spend in SQLite, and surface the same signals in the terminal, VS Code, and Claude Code—without routing prompts through a hosted observability vendor.

[![PyPI version](https://img.shields.io/pypi/v/prompt-budget-guard)](https://pypi.org/project/prompt-budget-guard/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![CI](https://github.com/FasterApiWeb/prompt-budget-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/FasterApiWeb/prompt-budget-guard/actions/workflows/ci.yml)
[![PyPI downloads](https://img.shields.io/pypi/dm/prompt-budget-guard)](https://pypi.org/project/prompt-budget-guard/)
[![VSIX](https://img.shields.io/badge/VSIX-0.1.0-blue)](https://github.com/FasterApiWeb/prompt-budget-guard/releases) <!-- version matches vscode-extension/package.json -->

## Why not only LangSmith / Helicone?

| | **Prompt Budget Guard** | **Typical hosted tracing** |
|---|:---:|:---:|
| Works fully **offline** (local DB, local `pbg`) | Yes | No |
| **IDE-native** gutter, status bar, hover | Yes | Rare |
| **Single binary** / PyInstaller CLI | Yes | N/A |
| **Pre-send** cost estimate (no API round-trip) | Yes | Usually post-hoc |

Hosted tools excel at trace search and team dashboards. This repo optimizes for *decision time*: the moment you choose model, trim context, or stop for the day.

## Install

Pick one path. Monorepo contributors should `git clone` and `make install-all` instead.

**pip**

```bash
pip install prompt-budget-guard pbg-cli pbg-mcp   # when published; from clone: pip install -e ./core -e ./cli -e ./mcp
pbg install --all
```

**brew**

```bash
brew install prompt-budget-guard   # formula ships when published upstream
```

**binary**

```bash
curl -fsSL https://github.com/FasterApiWeb/prompt-budget-guard/releases/latest/download/install-pbg.sh | sh
# Until the install script exists: grab `pbg-linux-amd64` / `pbg-macos-arm64` / `pbg-windows-amd64.exe` from GitHub Releases.
```

Set `PBG_DB` if you want the SQLite file outside the cwd (default `usage.db`).

## VS Code

**GIF (placeholder):** short screen capture: editor with a long `user_prompt = "..."` line, gutter showing `842 tok $0.0024`, status bar `pbg: $1.18 / $5.00`, hover opening the Haiku/Sonnet/Opus table, then a budget warning toast.

- **Gutter:** prompt-like lines (`system_prompt`, `user_prompt`, `PROMPT`) get debounced `pbg estimate --json`; color from window usage (green / yellow / red theme colors).
- **Status bar:** `pbg report --today --json` every 60s; click opens the static dashboard in Simple Browser.
- **Hover:** long string literals in `.py` / `.ts` / `.js` / `.go` / `.rs` → `pbg estimate --compare --json` (cached 30s).
- **Alerts:** after each refresh, `pbg budget check --json` vs `pbg.warningThreshold`; one warning or error per threshold crossing per session.

Docs: [docs/vscode-extension.md](docs/vscode-extension.md).

## CLI (six you reach for daily)

```text
$ pbg estimate "Summarize the attached logs for execs." --model sonnet
model=claude-sonnet-4-6  tokens=37  encoding=cl100k_base
cost (est.)=$0.0002  context=200000
░░░░░░░░░░░░░░░░░░░░░░░░ 0.0%

$ pbg pack src/auth/session.py src/auth/jwt.py --budget 8000 --query "refresh token rotation"
src/auth/session.py
src/auth/jwt.py

$ pbg compress "$(cat docs/spec.md)" | head -c 200
# …Spec… [ … middle elided … ] …end of spec…

$ pbg report --today
records=14  tokens=48210  cost=$0.38
daily budget: 100000 tokens  used: 48210

$ pbg dashboard --no-serve --data-dir ./out
Wrote out/dashboard_data.json and out/dashboard.html

$ pbg budget set --daily 100000 --project api
Set daily token budget for project 'api': 100000
```

Full flag matrix: [docs/cli-reference.md](docs/cli-reference.md).

## Claude Code MCP

Server: `pbg serve` (FastMCP HTTP). Configure via `pbg install --claude-code`.

**`estimate_tokens_tool`** — input: `{ "prompt": "Hello world" }`  
Output (abridged): `{ "tokens": 2, "cost_usd": 0.00000123, "window_pct": 0.001, "warning_level": "ok", "compare": { "haiku": {...}, "sonnet": {...}, "opus": {...} } }`

**`pack_context_tool`** — input: `{ "file_paths": ["./a.py"], "budget_tokens": 4000, "query": "errors", "pinned_files": [] }`  
Output: `{ "included": ["./a.py"], "dropped": [], "total_tokens": 1204, "savings_pct": 0.0 }`

**`check_budget_tool`** — input: `{ "project": "default", "period": "daily" }`  
Output: `{ "remaining_tokens": 95190, "remaining_usd": 0.0, "pct_used": 4.81, "over_budget": false }`

All eight tools: [docs/mcp-reference.md](docs/mcp-reference.md).

## Benchmarks (illustrative)

Local `scripts/benchmark.py --suite estimator` measures latency, not dollar savings. The table below shows **token economics** from library behaviour (same prompt; “after” = compressed or packed).

| Scenario | Before (tok) | After (tok) | Savings |
|---:|---:|---:|---:|
| Long README → `compress` (ellipsis, half budget) | 4 800 | 2 412 | ~49% |
| 12 files → `pack` @ 8k budget | 62 000 (sum) | 7 980 | ~87% of *excluded* mass |
| Chat stub → `estimate` (Sonnet) | 128 | 128 | 0% (measure only) |
| Repeat system block → `get_cache_hints_tool` | 3 100 | 2 048 cached segment | ~34% *addressable* |

Run latency: `python scripts/benchmark.py --mode latency --suite estimator --iterations 20`.  
Reproducible savings proof: `python scripts/benchmark.py --mode savings` (writes [BENCHMARK.md](BENCHMARK.md) and `benchmark_results.json`; JSON is gitignored by default).

## Architecture

```text
                    ┌─────────────────────────────┐
                    │  core: prompt_budget_guard  │
                    │  estimator · packer ·       │
                    │  compressor · tracker ·     │
                    │  chunker · pricing.toml     │
                    └──────────────┬──────────────┘
           ┌───────────────────────┼───────────────────────┐
           ▼                       ▼                       ▼
    ┌─────────────┐        ┌──────────────┐       ┌──────────────┐
    │  pbg (CLI)  │        │ VS Code ext │       │ FastMCP      │
    │  Click      │        │ TypeScript   │       │ pbg serve    │
    └─────────────┘        └──────────────┘       └──────────────┘
```

All three shells call the same library or spawn `pbg`; MCP tools log `surface="mcp"`.

## Roadmap

| Version | Focus |
|---------|--------|
| **v0.1** | Chunker, CLI, SQLite tracker, static dashboard, PyInstaller + CI. |
| **v0.2** | VS Code gutter / status / hover, MCP eight-tool server, `pbg install` wiring. |
| **v0.3** | Brew formula, install.sh, marketplace publishing polish. |
| **v1.0** | Stable JSON schemas, semver guarantees, migration guide from ad-hoc scripts. |
| **v1.1** | Team sync (optional remote aggregate), richer pack strategies, editor tests in CI. |

## Contributing & license

See [CONTRIBUTING.md](CONTRIBUTING.md). Documentation is built with MkDocs: `pip install mkdocs-material && python -m mkdocs build --strict`.

Licensed under the MIT License — see [LICENSE](LICENSE).
