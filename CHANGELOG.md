# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### core

- Token savings benchmark scenarios (`scripts/benchmark.py --mode savings`).

### cli

- `pbg install` flags for Claude MCP and VS Code VSIX.

### vscode-extension

- Gutter, status bar, hover, budget alerts; default `pbg.dailyBudget` 5 USD.

### mcp

- Eight FastMCP tools with SQLite audit (`surface=mcp`).

- Documentation: README, MkDocs site, CLI / VS Code / MCP references, CONTRIBUTING, issue templates.

---

## [1.0.0] — planned

### core

- Stable public API for `TokenEstimator`, `ContextPacker`, `UsageTracker`.

### cli

- Stable `pbg` command surface and JSON outputs for scripting.

### vscode-extension

- Marketplace listing and verified publisher.

### mcp

- Stable tool names and JSON schemas documented in `docs/mcp-reference.md`.

---

## [0.9.0] — planned

### core

- Hardened migrations and backup guidance.

### cli

- `pbg` config file support (optional).

### vscode-extension

- Automated extension tests in CI.

### mcp

- Auth hooks for multi-tenant MCP deployments.

---

## [0.8.0] — planned

### core

- Additional language support in chunker.

### cli

- `pbg doctor` for environment diagnostics.

### vscode-extension

- Workspace trust integration.

### mcp

- Rate limiting hints in tool responses.

---

## [0.7.0] — planned

### core

- Improved BM25 packing for monorepos.

### cli

- Richer `pbg report` breakdowns.

### vscode-extension

- Custom theme mapping for gutter colors.

### mcp

- Streaming-friendly estimate endpoints (if protocol allows).

---

## [0.6.0] — planned

### core

- Optional remote usage aggregate (opt-in).

### cli

- `pbg sync` stub for future cloud backends.

### vscode-extension

- Command palette discoverability improvements.

### mcp

- Tool versioning header in responses.

---

## [0.5.0] — planned

### core

- Packer symbol extraction restoration (tree-sitter) behind feature flag.

### cli

- Shell completions (`--help` already; generated completions).

### vscode-extension

- Walkthrough contribution.

### mcp

- Health check tool.

---

## [0.4.0] — planned

### core

- Benchmark suite wired to release gates.

### cli

- Binary install script `install.sh` documented in README.

### vscode-extension

- Telemetry off by default; optional anonymous metrics.

### mcp

- Docker image publish (optional).

---

## [0.3.0] — planned

### core

- Brew formula alignment (when upstream).

### cli

- `brew install prompt-budget-guard` one-liner.

### vscode-extension

- Open VSX publishing.

### mcp

- Example `mcp.json` for Claude Desktop.

---

## [0.2.0] — current development

### core

- Tree-sitter chunker; SQLite tracker; `pricing.toml`; savings benchmark mode.

### cli

- Click CLI: estimate, pack, compress, dashboard, budget, report, export, install, serve, version.

### vscode-extension

- Extension scaffold with `pbg` subprocess integration.

### mcp

- FastMCP server with eight tools.

---

## [0.1.0] — 2026-04-11

### core

- Initial `prompt-budget-guard` library: estimator, compressor, packer, tracker.

### cli

- Initial `pbg-cli` package.

### vscode-extension

- Initial TypeScript scaffold.

### mcp

- Initial `pbg-mcp` package.
