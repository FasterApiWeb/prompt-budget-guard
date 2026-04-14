# Tutorial — VS Code

Live token and cost feedback inside your editor, in under six minutes.

## Step 1 — Install the CLI first

The extension shells out to `pbg`. Install it via [one-liner](../installation/index.md) and verify:

```bash
pbg version
```

## Step 2 — Install the extension

From the VSIX:

```bash
code --install-extension prompt-budget-guard-*.vsix
```

Or from the Marketplace search `Prompt Budget Guard`.

![Step 2 — extension listing](../screenshots/tutorial-vscode-02-install.svg)

## Step 3 — Open a file with a prompt

Create `demo.py`:

```python
user_prompt = """
I would like you to please review the following code and provide
detailed feedback about any issues you might find, as well as
suggestions for improvement where appropriate. Thank you so much.
"""
```

Save the file and wait ~500 ms — the gutter next to `user_prompt` lights up with `N tok · $X`.

![Step 3 — gutter](../screenshots/tutorial-vscode-03-gutter.svg)

## Step 4 — Hover for the full breakdown

Hover over the string literal. A tooltip opens showing Haiku, Sonnet, and Opus cost side-by-side, plus the window-usage percentage.

![Step 4 — hover tooltip](../screenshots/tutorial-vscode-04-hover.svg)

## Step 5 — Status bar & click-through

The status bar shows `pbg: $X / $Y` — today's spend vs. your daily budget. Click it to open the static dashboard in VS Code's Simple Browser.

![Step 5 — status bar](../screenshots/tutorial-vscode-05-statusbar.svg)

## Step 6 — Budget alerts

When a file's estimated cost pushes you past your `pbg.warningThreshold`, you get a toast:

> ⚠️ pbg: this prompt would put you at 82% of today's budget.

One alert per threshold per session — no spam.

![Step 6 — alert toast](../screenshots/tutorial-vscode-06-alert.svg)

## Step 7 — Settings worth knowing

| Setting                  | Default | What it does                              |
| ------------------------ | ------- | ----------------------------------------- |
| `pbg.binaryPath`         | `pbg`   | Custom path to the `pbg` executable       |
| `pbg.warningThreshold`   | `0.7`   | Budget % that triggers yellow + toast     |
| `pbg.criticalThreshold`  | `0.9`   | Budget % that triggers red + error toast  |
| `pbg.defaultModel`       | `sonnet`| Model used for cost column in the gutter  |
| `pbg.pollIntervalMs`     | `60000` | Status bar refresh rate                   |

Full reference: [VS Code extension docs](../vscode-extension.md).
