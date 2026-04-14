# Benchmarks

pbg ships two benchmark modes:

| Mode       | What it measures                                           | Command                                     |
| ---------- | ---------------------------------------------------------- | ------------------------------------------- |
| `savings`  | Token savings vs a baseline, in % and USD                  | `python scripts/benchmark.py --mode savings`|
| `latency`  | Wall-clock time per operation (estimator / packer / compressor) | `python scripts/benchmark.py --mode latency` |

Both are fully reproducible — no network calls, no mock API keys.

## Token savings (current)

From the CI gate (`scripts/benchmark.py --mode savings`):

| Scenario | Original tok | Optimized tok | Savings % | Δ cost (USD) | Floor % |
|---|---:|---:|---:|---:|---:|
| Code review (500-line file → pack + compress) | 12 500 |  7 248 | 42.02 | 0.031521 | 40 |
| Verbose system prompt (~2k tok → compress)    |  2 015 |  1 066 | 47.10 | 0.005697 | 45 |
| Multi-file context (~50k tok → pack to 8k)    | 32 450 |  6 490 | 80.00 | 0.155760 | 84 |
| Repeated system prompt (10 turns, dedup model)| 12 510 |  1 665 | 86.69 | 0.065019 | 90 |

**Average savings: 63.95%**. The CI gate fails if any scenario drops below its `Floor %` or the average falls below 35%.

## Latency (illustrative)

Host: GitHub Actions `ubuntu-latest` (2 vCPU, 7 GB RAM), Python 3.11, 20 iterations each.

| Operation                         | Median     | p95        |
| --------------------------------- | ---------: | ---------: |
| `TokenEstimator.estimate` (1 kB)  | 0.8 ms     | 1.3 ms     |
| `TokenEstimator.estimate` (100 kB)| 18.4 ms    | 22.1 ms    |
| `Packer.pack` (12 files, 62k tok) | 91.2 ms    | 128.6 ms   |
| `Compressor.compress` (4.8k tok)  | 14.9 ms    | 19.8 ms    |
| `Tracker.record` + flush          | 2.2 ms     | 4.0 ms     |
| `review_graph.build` (30 files)   | 312.0 ms   | 420.5 ms   |

## Run it yourself

```bash
# Full savings sweep (writes BENCHMARK.md + benchmark_results.json)
python scripts/benchmark.py --mode savings

# Latency on just the estimator, 50 iterations
python scripts/benchmark.py --mode latency --suite estimator --iterations 50

# Compare two branches
git checkout main          && python scripts/benchmark.py --mode savings --json-out /tmp/main.json
git checkout my-branch     && python scripts/benchmark.py --mode savings --json-out /tmp/branch.json
python scripts/benchmark.py --diff /tmp/main.json /tmp/branch.json
```

## CI gate

`.github/workflows/ci.yml` runs:

```bash
python scripts/benchmark.py --mode savings \
  --min-scenario-pct 25 --min-avg-pct 35 \
  --json-out /tmp/benchmark_results.json
```

If any scenario regresses below 25% or the average below 35%, the PR is blocked. This guarantees that nobody silently ships a change that *costs* users money.

## Charts

![Savings chart](screenshots/benchmark-savings.svg)

![Latency chart](screenshots/benchmark-latency.svg)

_Charts regenerated each CI run via `scripts/benchmark.py --charts`._
