# Versioning policy

## Semantic versioning (Python packages)

`prompt-budget-guard`, `pbg-cli`, and `pbg-mcp` follow **SemVer** (`MAJOR.MINOR.PATCH`).

| Bump | When |
|------|------|
| **MAJOR** | Breaking API or CLI contract, removed commands, incompatible DB migrations. |
| **MINOR** | New commands, new MCP tools, new public library APIs, backward-compatible defaults. |
| **PATCH** | Bug fixes, dependency pins, docs-only, **pricing.toml** updates (always patch + CHANGELOG). |

Keep **core**, **cli**, and **mcp** versions aligned for coordinated releases unless a hotfix applies to one package only (then document skew in CHANGELOG).

## VS Code extension

- **Tags:** `ext-v1.0.0`, `ext-v1.1.0` (prefix **`ext-`**, then SemVer).
- **Workflow:** `.github/workflows/publish-vsix.yml` runs on **`release`** when `github.ref` matches `refs/tags/ext-v*`.

## Standalone CLI binaries (PyInstaller)

- **Tags:** `bin-v1.0.0` (prefix **`bin-`**, then SemVer).
- **Workflow:** `.github/workflows/publish-binary.yml` runs on **`release`** when the tag matches **`bin-v*`** **or** a normal **`v*`** release that is **not** an extension tag (`ext-v*` excluded).

## PyPI publish

- **Tags:** `v1.0.0`, `v1.2.3` — must **not** contain **`-ext`** (reserved / disambiguation). Extension releases use **`ext-v*`** only.
- **Workflow:** `.github/workflows/publish-pypi.yml` on matching **`v*`** releases.

## Pricing

Any change to **`core/pricing.toml`** (manual or `scripts/update_pricing.py`): **patch** bump of **`prompt-budget-guard`** and a **CHANGELOG** entry under **core**.
