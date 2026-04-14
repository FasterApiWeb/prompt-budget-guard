# Multi-project budgets

One pbg install, many projects, one SQLite file. Each project gets its own daily / monthly ceiling.

## Set budgets

```bash
pbg budget set --project api       --daily 100000 --monthly 2500000
pbg budget set --project docs      --daily  20000 --monthly  500000
pbg budget set --project prototype --daily   5000
```

## Switch the current project

```bash
export PBG_PROJECT=api
pbg estimate "..."              # logged under api
pbg report --project api
```

Or pass `--project` explicitly on every command.

## Enforce in CI

```bash
pbg budget check --project api --period daily || exit 1
```

Exit code is 2 when the project is over budget. Combine with `pbg estimate` to block expensive prompts *before* the call.

## Dashboard

```bash
pbg dashboard --project all
```

Produces a per-project stacked chart plus a total burn-down.

![Multi-project dashboard](../screenshots/feature-multi-project.svg)
