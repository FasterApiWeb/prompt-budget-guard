# Tutorial — CLI

This tutorial takes you from "never heard of pbg" to "I just saved 40% on a prompt" in about eight minutes.

## Step 1 — Install

Follow the [one-liner install](../installation/index.md). Verify:

```bash
pbg version
```

![Step 1 — pbg version output](../screenshots/tutorial-cli-01-version.svg)

## Step 2 — First estimate

```bash
pbg estimate "Summarize the attached logs for execs." --model sonnet
```

You will see:

```text
model=claude-sonnet-4-6  tokens=37  encoding=cl100k_base
cost (est.)=$0.0002  context=200000
░░░░░░░░░░░░░░░░░░░░░░░░ 0.0%
```

![Step 2 — first estimate](../screenshots/tutorial-cli-02-estimate.svg)

## Step 3 — Compare models side-by-side

```bash
pbg estimate "$(cat docs/quickstart.md)" --compare
```

The output shows Haiku, Sonnet, and Opus cost next to each other so you can pick the cheapest model that meets your quality bar.

![Step 3 — compare models](../screenshots/tutorial-cli-03-compare.svg)

## Step 4 — Compress a verbose prompt

```bash
pbg compress "$(cat docs/quickstart.md)" > quickstart.compressed.md
pbg estimate "$(cat quickstart.compressed.md)" --compare
```

Typical savings: **40–60%** on verbose prose, **0%** on code blocks (which pbg never touches).

![Step 4 — compress output](../screenshots/tutorial-cli-04-compress.svg)

## Step 5 — Pack many files into a budget

```bash
pbg pack 'core/src/**/*.py' --budget 8000 --query "budget enforcement"
```

`pack` BM25-ranks the files against the query and returns the subset that fits under the budget. Files you always want to include can be pinned with `--pin path/to/file.py`.

![Step 5 — pack result](../screenshots/tutorial-cli-05-pack.svg)

## Step 6 — Set and enforce a daily budget

```bash
pbg budget set --daily 100000 --project api
pbg budget check --project api
```

`budget check` exits **non-zero** when you are over the limit — pipe it into CI to fail builds that would blow your monthly budget.

```bash
pbg estimate "$(cat huge_prompt.txt)" || exit 1
```

![Step 6 — budget check](../screenshots/tutorial-cli-06-budget.svg)

## Step 7 — Review spend with the dashboard

```bash
pbg dashboard --data-dir ./out
```

Opens a local HTML dashboard showing today's tokens, cost, top projects, and budget burn-down. No data leaves your machine.

![Step 7 — dashboard](../screenshots/tutorial-cli-07-dashboard.svg)

## Step 8 — Done

You now have:

- An always-available `pbg` command
- A SQLite tracker (`usage.db`) recording every estimate
- A daily budget with CI-enforceable exit codes
- A static HTML dashboard you can bookmark

Next: hook the same engine into your editor — [VS Code tutorial](vscode.md).
