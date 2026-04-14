# Architecture

pbg is a **monorepo** with one library and three thin shells that all call into it.

```text
                    ┌─────────────────────────────┐
                    │  core: prompt_budget_guard  │
                    │  estimator · packer ·       │
                    │  compressor · tracker ·     │
                    │  chunker · caveman ·        │
                    │  review_graph · pricing     │
                    └──────────────┬──────────────┘
           ┌───────────────────────┼───────────────────────┐
           ▼                       ▼                       ▼
    ┌─────────────┐        ┌──────────────┐       ┌──────────────┐
    │  pbg (CLI)  │        │  VS Code ext │       │  FastMCP     │
    │  Click      │        │  TypeScript  │       │  pbg serve   │
    └─────────────┘        └──────────────┘       └──────────────┘
           │                       │                       │
           └───────────────┬───────┴──────────┬────────────┘
                           ▼                  ▼
                    ┌────────────┐      ┌────────────┐
                    │ usage.db   │      │ dashboard  │
                    │ (SQLite)   │      │ (static)   │
                    └────────────┘      └────────────┘
```

## Packages

| Path                 | Wheel                  | Responsibility                                     |
| -------------------- | ---------------------- | -------------------------------------------------- |
| `core/`              | `prompt-budget-guard`  | Library — tokenizer, packer, compressor, tracker  |
| `cli/`               | `pbg-cli`              | Click-based CLI → the `pbg` entry point            |
| `mcp/`               | `pbg-mcp`              | FastMCP server exposing nine pbg tools             |
| `vscode-extension/`  | `prompt-budget-guard.vsix` | Gutter + hover + status bar                    |
| `skills/`            | `prompt-budget-guard.zip`  | Claude Code / Claude.ai skill bundle           |
| `skill-web/`         | *(zip)*                | Web-only variant for claude.ai                     |
| `scripts/`           | *(source only)*        | Benchmark, release notes, pricing sync             |

## Rules

1. **Library-first.** Anything the user might call programmatically lives in `core/`. Shells (cli/mcp/extension) must not reimplement logic.
2. **One `pbg` binary.** The single CLI entry point covers every feature — no `pbg-lint`, `pbg-pack`, `pbg-compress` subcommands-as-binaries.
3. **Stable JSON.** Every CLI command supports `--json`; every MCP tool returns the same shape. Breaking JSON = major version bump.
4. **No network I/O in core.** Network calls live in the CLI or MCP shells, never in `core/`. This keeps `core/` testable offline.
5. **SQLite is the single source of truth.** Reports, dashboards, and budget gates all read from `usage.db`.
6. **Pricing is data.** `core/pricing.toml` is the authoritative rate table; `scripts/update_pricing.py` refreshes it weekly.

## Build graph

```text
core/  ──►  cli/
core/  ──►  mcp/
core/  ──►  vscode-extension/ (via spawn, not import)
core/  ──►  skills/          (via CLI examples)
```

## Data flow — a single estimate

1. User types `pbg estimate "..."`.
2. `cli/src/pbg_cli/cli.py` loads `TokenEstimator` from `prompt_budget_guard`.
3. `TokenEstimator` consults `pricing.toml` for rate, tiktoken for token count.
4. CLI prints human text (or `--json`).
5. `Tracker.record(...)` writes a row to `usage.db`.
6. `Tracker.today_totals()` returns running totals that the status bar polls every 60 s.

## Monorepo vs multirepo

Why a monorepo?

- **Atomic refactors** of `core/` + `cli/` + `mcp/` in one PR.
- **Single CI** enforces the benchmark gate across all surfaces.
- **One installer** ships the binary and the Python wheels from the same release.
- **One docs site** (MkDocs) covers every surface.

Why not multirepo?

- Shared pricing/version drift.
- Impossible to land cross-surface features without coordinated tagging.
- Unclear ownership for the skill bundle, which references CLI docs directly.
