# Prompt Budget Guard

**The token cost layer that travels with you.**

Estimate tokens and dollars before you send, pack files into a budget, track spend in SQLite, and surface the same signals in the terminal, VS Code, and Claude Code—without routing prompts through a hosted observability vendor.

[![PyPI version](https://img.shields.io/pypi/v/prompt-budget-guard)](https://pypi.org/project/prompt-budget-guard/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![CI](https://github.com/FasterApiWeb/prompt-budget-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/FasterApiWeb/prompt-budget-guard/actions/workflows/ci.yml)
[![PyPI downloads](https://img.shields.io/pypi/dm/prompt-budget-guard)](https://pypi.org/project/prompt-budget-guard/)
[![VSIX](https://img.shields.io/badge/VSIX-0.1.0-blue)](https://github.com/FasterApiWeb/prompt-budget-guard/releases) <!-- version matches vscode-extension/package.json -->
[![Not a log reader](https://img.shields.io/badge/not_a-log_reader-red)](#why-not-x)
[![Skill: install in 1 line](https://img.shields.io/badge/skill-install%20in%201%20line-blueviolet)](https://raw.githubusercontent.com/FasterApiWeb/prompt-budget-guard/main/install-skill.sh)

## Why not X?

### Why not caveman?

- caveman compresses Claude's OUTPUT style — it acts after your input tokens are spent
- pbg compresses your INPUT before the call — saves money on the input side
- caveman has no tracking, no budgets, no file packing, no VS Code integration
- caveman + pbg are complementary: use both for maximum savings

### Why not Claude Token Monitor / Code Usage Tracker / similar extensions?

- All existing VS Code Claude extensions are JSONL log readers
- They report what already happened — no pre-send estimation
- None of them can compress prompts or pack file context
- pbg does all three: pre-send estimate + active compression + bin-packing
- pbg also works in CLI and Claude Code MCP, not just VS Code

### Why not LangSmith or Helicone?

- Both require your prompts to leave your machine
- Both are post-hoc — they log after the API call completes
- pbg is local-first SQLite: no egress, air-gap safe
- pbg enforces budgets with CLI exit codes (scriptable in CI)

### Who should use all of them together?

- Use caveman for shorter Claude Code responses
- Use pbg for cost estimation, compression, and budget control
- Use LangSmith for team-wide observability with cloud storage

## Install

**One line, every platform** — the installer auto-detects your OS and architecture and drops a single `pbg` binary on your `PATH`.

```bash
curl -fsSL https://raw.githubusercontent.com/FasterApiWeb/prompt-budget-guard/main/install.sh | sh
```

Windows PowerShell: `iwr -useb https://raw.githubusercontent.com/FasterApiWeb/prompt-budget-guard/main/install.ps1 | iex`

Per-platform walkthroughs with screenshots: [Linux](docs/installation/linux.md) · [macOS](docs/installation/macos.md) · [Windows](docs/installation/windows.md) · [Docker](docs/installation/docker.md) · [From source](docs/installation/from-source.md).

### Other paths

```bash
pip install prompt-budget-guard pbg-cli pbg-mcp   # pip (Python 3.11+)
brew install fasterapiweb/pbg/prompt-budget-guard # macOS Homebrew
pbg install --all                                 # wire CLI + VS Code + Claude Code MCP
```

**Monorepo contributors** — `git clone && make install-all`. One tree, four packages (`core/`, `cli/`, `mcp/`, `vscode-extension/`) sharing a single version, lint, test, and release pipeline.

Set `PBG_DB` if you want the SQLite file outside the cwd (default `usage.db`).

![Single-command install](docs/screenshots/install-oneliner.svg)

## Use as a Skill

### Install in Claude Code

**One-line install:**

```bash
curl -fsSL https://raw.githubusercontent.com/FasterApiWeb/prompt-budget-guard/main/install-skill.sh | bash
```

**Manual steps:**
1. Download the latest `prompt-budget-guard.zip` from [GitHub Releases](https://github.com/FasterApiWeb/prompt-budget-guard/releases/latest).
2. Unzip into `~/.claude/skills/prompt-budget-guard/` (or `.claude/skills/` for a project-scoped install).
3. Restart Claude Code.

**Verify:** type `/pbg` in Claude Code — a skill command menu should appear.

### Install in claude.ai

1. Go to [Settings → Capabilities](https://claude.ai/settings/capabilities) and enable **Code execution and file creation**.
2. Go to [Settings → Customize → Skills](https://claude.ai/settings/customize) and click **+** → **Create skill**.
3. Upload `prompt-budget-guard.zip` from [GitHub Releases](https://github.com/FasterApiWeb/prompt-budget-guard/releases/latest) and wait for processing (10–30 s).
4. Toggle `prompt-budget-guard` **ON** in the Skills list, then open a new chat and type `/pbg` to verify.

Full walkthrough: [docs/claudeai-skill-guide.md](docs/claudeai-skill-guide.md).

### Use in Claude Projects

1. Open your Project and click **Instructions → Edit**.
2. Paste the template from [docs/claude-projects-template.md](docs/claude-projects-template.md).

**Minimal 200-token variant** (paste directly into Project Instructions):

```
## pbg — Prompt Budget Guard

Pricing (USD / 1M tok): haiku-4.5 $0.80 in / $4.00 out · sonnet-4.6 $3.00 / $15.00 · opus-4.6 $15.00 / $75.00
Cost formula: (N_in/1M × rate_in) + (N_in×0.20/1M × rate_out)

Auto-estimate when prompt >1 000 tok, doc analysis, or user asks about cost.
Output: [pbg estimate]  ~{N} tok · ${cost:.4f} · {pct:.1f}% window · {model}

Compress: strip filler ("I would like you to", "Please note that", "As mentioned above", etc.).
Never modify code blocks, URLs, or numbers.
Budget: warn >$0.05/call · confirm >$0.10/call · warn >70% context · critical >90%.
```

### Use in Claude API

**Pattern 1 — system prompt injection** (quickest, ~300-token overhead per call):

```python
from pathlib import Path
import anthropic

SKILL_TEXT = Path("~/.claude/skills/prompt-budget-guard/SKILL.md").expanduser().read_text()
client = anthropic.Anthropic()
response = client.messages.create(
    model="claude-sonnet-4-6", max_tokens=1024,
    system=SKILL_TEXT,
    messages=[{"role": "user", "content": "Estimate cost for a 5 000-token prompt to Opus 4.6."}],
)
```

All patterns (native Skills API, pre-send budget guard): [docs/api-skill-guide.md](docs/api-skill-guide.md).

### What the skill does

| Command | Description |
|---|---|
| `/pbg` | Open the skill command menu |
| `/estimate` | Token count + cost table across models |
| `/pack` | Fit files into a token budget (BM25-ranked) |
| `/compress` | Strip filler phrases and deduplicate sentences |
| `/recommend` | Suggest the cheapest model for a task |
| `/budget` | Set a per-session or daily spend ceiling |
| `/report` | Session cost summary |

**Natural language triggers** (no slash needed):

- "How many tokens is this prompt?" → auto-estimates and shows cost table
- "This is getting expensive, compress it" → runs `/compress`
- "Which model should I use for this?" → runs `/recommend`
- "Don't let me spend more than $0.10 today" → runs `/budget`
- "Show me my spend so far" → runs `/report`

**Works with:** claude.ai · Claude Code · Claude Projects · Claude API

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

All nine tools (including `read_session_tool` for live session stats): [docs/mcp-reference.md](docs/mcp-reference.md).

## Features

| Feature | What it does | Surface |
|---|---|---|
| **Estimate** | Pre-send token + cost across Haiku / Sonnet / Opus | CLI · VS Code · MCP · Skill |
| **Pack** | BM25-rank files and fit them into a token budget | CLI · MCP |
| **Compress** | Strip filler phrases and duplicate sentences (input) | CLI · MCP · Skill |
| **Caveman mode** (new) | Shape Claude's **output** to be terser (25–55% output savings) — inspired by [JuliusBrussee/caveman](https://github.com/JuliusBrussee/caveman) | CLI · MCP · VS Code |
| **Review graph** (new) | Graph-based PR review — topologically packs each node with its callers and emits structured findings — inspired by [tirth8205/code-review-graph](https://github.com/tirth8205/code-review-graph) | CLI · MCP · VS Code |
| **Cache hints** | Suggest cache-boundary cuts for Claude prompt caching | CLI · MCP |
| **Lint** | Static rules for wasted tokens, duplicate sentences, bad JSON fences | CLI (CI gate) |
| **Multi-project budgets** | Daily / monthly limits per project, CI-enforced | CLI · VS Code · MCP |
| **Tracker + dashboard** | Local SQLite + static HTML dashboard, no egress | CLI · VS Code |

Everything composes: `pbg compress | pbg caveman | pbg estimate` pipes one feature into the next and rolls the savings into the same `pbg report`.

Full feature docs: [docs/features/](docs/features/index.md).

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

## Documentation

Full MkDocs site: **[fasterapiweb.github.io/prompt-budget-guard](https://fasterapiweb.github.io/prompt-budget-guard)** (also buildable locally).

```bash
pip install mkdocs-material
python -m mkdocs serve     # http://127.0.0.1:8000
python -m mkdocs build --strict
```

Site map:

- [Quickstart](docs/quickstart.md)
- [Installation](docs/installation/index.md) — Linux / macOS / Windows / Docker / source
- [Tutorials](docs/tutorials/index.md) — CLI / VS Code / MCP / Skill / Library
- [Features](docs/features/index.md) — caveman · review graph · cache hints · lint · multi-project
- [Benchmarks](docs/benchmarks.md)
- [Architecture](docs/architecture.md)
- [Contributing](CONTRIBUTING.md)

## Contributing

We welcome PRs on every surface. The short version:

```bash
git clone https://github.com/FasterApiWeb/prompt-budget-guard.git
cd prompt-budget-guard
make install-dev    # editable install + pre-commit hooks
make test lint      # run before pushing
make benchmark BENCH_MODE=savings   # required for perf-sensitive PRs
```

Every PR must keep the savings benchmark ≥ 35% average (and ≥ 25% on every scenario) — this CI gate is what guarantees pbg never quietly regresses into costing users money. Full contributor guide: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Licensed under the MIT License — see [LICENSE](LICENSE).
