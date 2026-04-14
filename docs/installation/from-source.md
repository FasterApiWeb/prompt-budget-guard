# Build from source (monorepo)

Prompt Budget Guard is a **single repository** containing four packages:

```
prompt-budget-guard/
├── core/              # prompt_budget_guard library (Python)
├── cli/               # pbg CLI wrapper  (Python, Click)
├── mcp/               # pbg serve       (FastMCP server)
├── vscode-extension/  # VS Code gutter + hover extension (TypeScript)
├── skills/            # Claude Code / Claude.ai skill pack
├── scripts/           # benchmark, release, compress helpers
└── docs/              # MkDocs site (this page)
```

A single `make install-all` wires all Python packages in editable mode. The VS Code extension is built separately with `npm`.

## Prerequisites

| Component        | Version         |
| ---------------- | --------------- |
| Python           | 3.11, 3.12, 3.13 |
| Node.js          | 20+             |
| npm              | 10+             |
| git              | 2.30+           |

## Clone & install

```bash
git clone https://github.com/FasterApiWeb/prompt-budget-guard.git
cd prompt-budget-guard
python3.11 -m venv .venv && source .venv/bin/activate
make install-all
```

`make install-all` runs the equivalent of:

```bash
pip install -e "./core[dev]"
pip install -e "./cli"
pip install -e "./mcp"
```

All three packages share the same `prompt_budget_guard` import namespace but ship as independent wheels.

## Build the VS Code extension

```bash
cd vscode-extension
npm ci
npm run compile
npm run package   # emits prompt-budget-guard-<version>.vsix
code --install-extension prompt-budget-guard-*.vsix
```

## Build the stand-alone binary

```bash
pip install pyinstaller
pyinstaller cli/pbg.spec
ls dist/pbg    # single-file binary for your host platform
```

CI does the same on Linux, macOS (arm64), and Windows — see `.github/workflows/publish-binary.yml`.

## Run tests & lints locally

```bash
make test     # pytest on core/tests
make lint     # ruff + mypy + eslint
make benchmark BENCH_MODE=savings
```

## Layout invariants

- **Library-first:** everything in `cli/`, `mcp/`, and the extension calls into `core/`.
- **No cross-package imports** beyond `prompt_budget_guard`.
- **Single `pricing.toml`** lives at `core/pricing.toml`; CLI & MCP read it via `prompt_budget_guard.pricing`.
- **Single `pbg` entry point**, whether you install from pip, brew, or the binary.
