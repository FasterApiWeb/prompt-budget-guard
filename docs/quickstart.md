# Five-minute quickstart

Assume Python 3.11+, repo cloned, and from repo root:

## Minute 1 — install

```bash
pip install -e "./core[dev]" -e "./cli" -e "./mcp"
pbg install --all
```

(`pip install prompt-budget-guard` alone installs the library; add `pbg-cli` / editable `cli` when published.)

## Minute 2 — first estimate

```bash
pbg estimate "Your first prompt: summarize this week's incidents."
```

Add `--json` for machine-readable output.

## Minute 3 — VS Code

Open the folder in VS Code with the extension installed (`pbg install --vscode` after building the VSIX, or load the extension in F5 dev host). Open a `.py` file with `user_prompt = "..."` — gutter appears after ~500ms if `pbg` is on `PATH`.

## Minute 4 — pack sources

```bash
pbg pack src/**/*.py --budget 8000 --query "auth bug"
```

Use `--pin path/to/file.py` to force-include files.

## Minute 5 — dashboard

```bash
pbg dashboard --data-dir ./dashboard-out --no-serve
```

Serve the same directory over HTTP (default `pbg dashboard`) so `dashboard_data.json` loads in the browser.

Next: [CLI reference](cli-reference.md), [MCP reference](mcp-reference.md).
