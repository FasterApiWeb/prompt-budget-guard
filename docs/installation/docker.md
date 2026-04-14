# Docker

Run `pbg` inside a container for CI, air-gapped servers, or one-off estimates without polluting your host.

## Pull the image

```bash
docker pull ghcr.io/fasterapiweb/prompt-budget-guard:latest
```

## Estimate a prompt

```bash
docker run --rm -v "$PWD:/work" -w /work \
  ghcr.io/fasterapiweb/prompt-budget-guard:latest \
  estimate "Summarize the incident report" --model sonnet
```

## Pack a repo into a budget

```bash
docker run --rm -v "$PWD:/work" -w /work \
  ghcr.io/fasterapiweb/prompt-budget-guard:latest \
  pack 'src/**/*.py' --budget 8000 --query "auth refactor"
```

## Persist the SQLite tracker

Mount a volume so usage data survives container restarts:

```bash
docker run --rm \
  -v pbg-data:/data \
  -e PBG_DB=/data/usage.db \
  -v "$PWD:/work" -w /work \
  ghcr.io/fasterapiweb/prompt-budget-guard:latest \
  report --today
```

## Run the MCP server

```bash
docker run --rm -p 8765:8765 \
  ghcr.io/fasterapiweb/prompt-budget-guard:latest \
  serve --host 0.0.0.0 --port 8765
```

![Docker MCP](../screenshots/docker-mcp.svg)

## Build locally

```bash
git clone https://github.com/FasterApiWeb/prompt-budget-guard.git
cd prompt-budget-guard
docker build -t pbg:dev .
```
