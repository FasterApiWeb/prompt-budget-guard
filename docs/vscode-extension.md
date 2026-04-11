# VS Code extension

The extension shells out to **`pbg`** for estimates and spend; it does not embed Python.

## Install

- **Marketplace:** when published, search **Prompt Budget Guard** in the Extensions view. Until then, use VSIX or F5 dev host.
- **Manual VSIX:** build `vscode-extension/prompt-budget-guard.vsix` (`npm ci && npm run package` in `vscode-extension/`), then **Install from VSIX…** or `code --install-extension path/to/prompt-budget-guard.vsix`.

## Configuration

| Setting | Type | Default | Valid values |
|---------|------|---------|----------------|
| **`pbg.executablePath`** | string | `pbg` | Any executable name or absolute path to `pbg`. |
| **`pbg.model`** | enum | `sonnet` | `haiku` \| `sonnet` \| `opus` |
| **`pbg.dailyBudget`** | number (USD) | **5** | `≥ 0`; use **0** to hide the `/ $cap` denominator unless the DB exposes a USD limit. |
| **`pbg.showGutter`** | boolean | `true` | `true` \| `false` |
| **`pbg.warningThreshold`** | number | `80` | **1–100** (percent of daily token budget before toast). |

## Features

### Gutter decorator

- **Triggers:** Document contains `system_prompt`, `user_prompt`, or `PROMPT` in the first ~2000 scanned lines; per-line RHS string extracted after `=`. Debounce **500 ms** after edits. Skips files containing NUL bytes.
- **Shows:** `N tok $0.00xx` plus **⚠** / **✕** when `warning_level` is `warning` / `critical`; color uses theme keys **`pbg.tokenCostLow`**, **`pbg.tokenCostMed`**, **`pbg.tokenCostHigh`**.
- **Screenshot:** narrow right margin on a dark theme, monospace cost aligned past long assignment lines.

### Status bar

- **Triggers:** On activate and every **60 s**; immediate refresh after **`pbg.estimate`** command.
- **Shows:** `pbg: $spent / $cap` when **`pbg.dailyBudget`** or DB USD cap applies; else `pbg: $spent today`. Color shifts by spend ratio (theme error/warning/prominent).
- **Screenshot:** bottom-right status area with click target on the `pbg:` label.

### Hover (multi-model)

- **Triggers:** Cursor on opening quote of a string literal **> 50** chars in `.py`, `.ts`, `.js`, `.go`, `.rs`.
- **Shows:** Markdown table (Haiku / Sonnet / Opus) from **`pbg estimate --compare --json`**; 30 s in-memory cache by prompt hash.
- **Screenshot:** hover card over a triple-quoted block with a compact table.

### Budget alert

- **Triggers:** After each status bar refresh: **`pbg budget check --json`** vs **`pbg.warningThreshold`** and `over_budget`.
- **Shows:** `showWarningMessage` or `showErrorMessage` with **Open Dashboard** / **Dismiss**; at most one crossing per threshold per session.

## Command palette

| Command ID | Title |
|------------|--------|
| **`pbg.estimate`** | Estimate selection or prompt via `pbg estimate --json` |
| **`pbg.openDashboard`** | Regenerate dashboard files and open Simple Browser |
| **`pbg.setBudget`** | `InputBox` → `pbg budget set --daily …` |

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| **`pbg` not found** | Set **`pbg.executablePath`** to the full path of the binary or ensure `pbg` is on `PATH` (same shell VS Code inherits). |
| **Stale estimates** | Gutter/hover always spawn a fresh `pbg` call except hover’s 30 s cache; reload window or shorten cache in code if you fork. |
| **No gutter decorations** | Enable **`pbg.showGutter`**; confirm the file mentions **`system_prompt` / `user_prompt` / `PROMPT`**; check **`pbg`** stderr in a terminal manually. |

## Suggested keybindings

Add to `keybindings.json`:

```json
{
  "key": "ctrl+shift+e",
  "command": "pbg.estimate",
  "when": "editorTextFocus"
}
```

Pick a chord that does not collide with your locale or extension pack.
