# prompt-budget-guard

Monorepo for token estimation, context packing, usage tracking, and related surfaces.

## Layout

| Path | Description |
|------|-------------|
| `core/` | Python library `prompt-budget-guard` (`core/src/prompt_budget_guard/`) |
| `core/pricing.toml` | Model API rates and context windows (see `scripts/update_pricing.py`) |
| `skills/prompt-budget-guard/` | Claude **Skill** (`SKILL.md`) — zip and upload in Claude / Projects / Claude Code |
| `cli/` | `pbg` CLI (`pbg-cli`) |
| `mcp/` | MCP HTTP server (`pbg-mcp`, `pbg-serve`) |
| `vscode-extension/` | VS Code extension (TypeScript) |
| `scripts/` | Benchmarks and utilities |

## Quick start

```bash
make install-all   # editable: core + cli + mcp
make test
make lint
```

Python 3.11+ is required. Install the library alone with `pip install -e "./core[dev]"`.

## Publishing

- **PyPI**: `core` is the distributable package; see `.github/workflows/publish-pypi.yml`.
- **VSIX**: `make build-ext` or the publish workflow for the extension.
- **CLI binary**: `.github/workflows/publish-binary.yml` (PyInstaller smoke build).
