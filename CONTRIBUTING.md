# Contributing

## 1. Python (core + cli + mcp)

```bash
git clone https://github.com/FasterApiWeb/prompt-budget-guard.git
cd prompt-budget-guard
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e "./core[dev]" -e "./cli" -e "./mcp"
pip install pre-commit && pre-commit install
```

Run **`make test`**, **`make lint`**, or **`python -m pytest core/tests --cov=prompt_budget_guard --cov-fail-under=80`**.

## 2. VS Code extension (TypeScript)

```bash
cd vscode-extension
npm ci
npm run compile
npm run watch   # optional: rebuild on save
```

In VS Code: **Run → Start Debugging** (F5) with **`vscode-extension`** folder open to launch an Extension Development Host.

## 3. Add a new CLI command

1. Add **`@main.command("name")`** (or **`@budget_grp.command`**) in **`cli/src/pbg_cli/cli.py`**.
2. Declare Click options with types, defaults, and help strings.
3. Reuse **`_tracker()`**, **`TokenEstimator`**, etc., from **`prompt_budget_guard`**.
4. Document in **`docs/cli-reference.md`** (syntax, defaults, three examples, exit codes).
5. Add tests if the command encodes policy (JSON shape, exit codes); smoke-test manually otherwise.

## 4. Add a new MCP tool

1. Register **`@mcp.tool()`** in **`mcp/src/pbg_mcp/mcp_server.py`** with typed **`Annotated[..., Field(...)]`** args.
2. Call library code; end with **`_log_mcp(...)`** when the tool should leave an audit row (**`surface="mcp"`**).
3. Export stable JSON-serializable dicts only.
4. Document in **`docs/mcp-reference.md`** (schemas, example pair, errors).

## 5. Add a new VS Code feature

1. Extend **`vscode-extension/src/`** (new module or extend **`extension.ts`**).
2. Register disposables on **`context.subscriptions`**; dispose in **`deactivate`** if needed.
3. Run **`npm run compile`** and **`npm run lint`**.
4. Update **`docs/vscode-extension.md`** and **`README.md`** if user-visible.

## 6. PR checklist

- [ ] **`python -m pytest core/tests`** passes; coverage **≥ 80%** on **`prompt_budget_guard`** where applicable.
- [ ] **`ruff check` / `ruff format --check`** clean for Python; **`mypy`** clean for configured packages.
- [ ] **`vscode-extension`**: **`npm run compile`** + **`npm run lint`**.
- [ ] If performance-sensitive: run **`scripts/benchmark.py`** and note before/after in the PR.
- [ ] Docs: **`README.md`**, **`docs/*.md`**, or **`mkdocs.yml`** nav updated.
- [ ] **Changelog:** add a line under **`CHANGELOG.md`** (create file at repo root if absent) or the PR description lists user-facing changes.

## 7. Commit style

Use [Conventional Commits](https://www.conventionalcommits.org/): **`feat:`**, **`fix:`**, **`docs:`**, **`chore:`**, **`test:`**, **`refactor:`**, **`ci:`**. Example: **`feat(cli): add pbg foo --bar`**.

## 8. Issue templates

Use GitHub issue forms under **`.github/ISSUE_TEMPLATE/`**:

- **Bug** — which surface? (core / CLI / VS Code / MCP / CI), version, repro, expected vs actual.
- **Feature** — surface, motivation, acceptance criteria.
- **Benchmark** — hardware, dataset size, command line, before/after numbers.
