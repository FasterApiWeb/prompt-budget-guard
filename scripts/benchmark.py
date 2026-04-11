#!/usr/bin/env python3
"""Benchmark script for prompt-budget-guard components."""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import click

from prompt_budget_guard.compressor import CompressionStrategy, ContextCompressor
from prompt_budget_guard.estimator import TokenEstimator
from prompt_budget_guard.packer import PackingStrategy, TokenBudgetPacker

# ---------------------------------------------------------------------------
# Benchmark harness
# ---------------------------------------------------------------------------

LOREM = (
    "Lorem ipsum dolor sit amet, consectetur adipiscing elit. "
    "Sed do eiusmod tempor incididunt ut labore et dolore magna aliqua. "
    "Ut enim ad minim veniam, quis nostrud exercitation ullamco laboris "
    "nisi ut aliquip ex ea commodo consequat. "
) * 50


@dataclass
class BenchResult:
    name: str
    iterations: int
    times_ms: list[float] = field(default_factory=list)

    @property
    def mean_ms(self) -> float:
        return statistics.mean(self.times_ms) if self.times_ms else 0.0

    @property
    def median_ms(self) -> float:
        return statistics.median(self.times_ms) if self.times_ms else 0.0

    @property
    def stdev_ms(self) -> float:
        return statistics.stdev(self.times_ms) if len(self.times_ms) > 1 else 0.0

    @property
    def min_ms(self) -> float:
        return min(self.times_ms) if self.times_ms else 0.0

    @property
    def max_ms(self) -> float:
        return max(self.times_ms) if self.times_ms else 0.0

    def display(self) -> str:
        return (
            f"  {self.name:<40} "
            f"mean={self.mean_ms:7.2f}ms  "
            f"median={self.median_ms:7.2f}ms  "
            f"stdev={self.stdev_ms:6.2f}ms  "
            f"[{self.min_ms:.2f}-{self.max_ms:.2f}ms]  "
            f"n={self.iterations}"
        )


def run_benchmark(name: str, fn: Callable[[], object], iterations: int) -> BenchResult:
    result = BenchResult(name=name, iterations=iterations)
    # Warm-up
    for _ in range(min(3, iterations)):
        fn()
    # Timed runs
    for _ in range(iterations):
        t0 = time.perf_counter()
        fn()
        t1 = time.perf_counter()
        result.times_ms.append((t1 - t0) * 1000)
    return result


# ---------------------------------------------------------------------------
# Benchmark suites
# ---------------------------------------------------------------------------


def bench_estimator(model: str, iterations: int) -> list[BenchResult]:
    estimator = TokenEstimator(model=model)
    short = "Hello, world!"
    medium = LOREM[:500]
    long_ = LOREM

    return [
        run_benchmark(
            f"estimate short ({len(short)} chars)",
            lambda: estimator.estimate(short),
            iterations,
        ),
        run_benchmark(
            f"estimate medium ({len(medium)} chars)",
            lambda: estimator.estimate(medium),
            iterations,
        ),
        run_benchmark(
            f"estimate long ({len(long_)} chars)",
            lambda: estimator.estimate(long_),
            iterations,
        ),
        run_benchmark(
            "estimate_messages (5 messages)",
            lambda: estimator.estimate_messages([{"role": "user", "content": medium}] * 5),
            iterations,
        ),
        run_benchmark(
            "count_tokens long",
            lambda: estimator.count_tokens(long_),
            iterations,
        ),
        run_benchmark(
            "truncate_to_token_limit (1000→100)",
            lambda: estimator.truncate_to_token_limit(long_, 100),
            iterations,
        ),
    ]


def bench_packer(model: str, iterations: int) -> list[BenchResult]:
    texts = [LOREM[i * 50 : (i + 1) * 50] for i in range(100)]
    results: list[BenchResult] = []

    for strategy in PackingStrategy:
        packer: TokenBudgetPacker[str] = TokenBudgetPacker(
            model=model, budget=500, strategy=strategy
        )
        results.append(
            run_benchmark(
                f"pack 100 items ({strategy.value})",
                lambda p=packer: p.pack(texts),
                iterations,
            )
        )

    packer_split: TokenBudgetPacker[str] = TokenBudgetPacker(model=model, budget=200)
    results.append(
        run_benchmark(
            "split_chunks (long text, budget=200)",
            lambda: packer_split.split_chunks(LOREM),
            iterations,
        )
    )
    return results


def bench_compressor(model: str, iterations: int) -> list[BenchResult]:
    long_text = LOREM
    target = 100
    results: list[BenchResult] = []

    non_api_strategies = [
        CompressionStrategy.TRUNCATE,
        CompressionStrategy.ELLIPSIS_MIDDLE,
        CompressionStrategy.REMOVE_WHITESPACE,
        CompressionStrategy.STRIP_COMMENTS,
        CompressionStrategy.SENTENCE_TRIM,
    ]

    for strategy in non_api_strategies:
        compressor = ContextCompressor(model=model, target_tokens=target, strategy=strategy)
        results.append(
            run_benchmark(
                f"compress long text ({strategy.value})",
                lambda c=compressor: c.compress(long_text),
                iterations,
            )
        )

    compressor_auto = ContextCompressor(model=model, target_tokens=target)
    results.append(
        run_benchmark(
            "auto_compress long text",
            lambda: compressor_auto.auto_compress(long_text),
            iterations,
        )
    )
    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@click.command()
@click.option(
    "--suite",
    type=click.Choice(["all", "estimator", "packer", "compressor"]),
    default="all",
    show_default=True,
    help="Which benchmark suite to run.",
)
@click.option(
    "--model",
    default="gpt-4o",
    show_default=True,
    help="LLM model name for tokenisation.",
)
@click.option(
    "--iterations",
    "-n",
    default=50,
    show_default=True,
    type=int,
    help="Number of timed iterations per benchmark.",
)
@click.option("--csv", "output_csv", default=None, help="Write results to a CSV file.")
def main(suite: str, model: str, iterations: int, output_csv: str | None) -> None:
    """Benchmark prompt-budget-guard components."""
    click.echo(f"\nRunning benchmarks: suite={suite!r}, model={model!r}, n={iterations}\n")
    click.echo("=" * 90)

    all_results: list[BenchResult] = []

    suites: dict[str, Callable[[], list[BenchResult]]] = {
        "estimator": lambda: bench_estimator(model, iterations),
        "packer": lambda: bench_packer(model, iterations),
        "compressor": lambda: bench_compressor(model, iterations),
    }

    selected = list(suites.keys()) if suite == "all" else [suite]

    for suite_name in selected:
        click.echo(f"\n[{suite_name.upper()}]")
        results = suites[suite_name]()
        for r in results:
            click.echo(r.display())
        all_results.extend(results)

    click.echo("\n" + "=" * 90)
    click.echo(f"Total benchmarks: {len(all_results)}")

    if output_csv:
        import csv
        from pathlib import Path

        path = Path(output_csv)
        with path.open("w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(
                ["name", "iterations", "mean_ms", "median_ms", "stdev_ms", "min_ms", "max_ms"]
            )
            for r in all_results:
                writer.writerow(
                    [
                        r.name,
                        r.iterations,
                        f"{r.mean_ms:.4f}",
                        f"{r.median_ms:.4f}",
                        f"{r.stdev_ms:.4f}",
                        f"{r.min_ms:.4f}",
                        f"{r.max_ms:.4f}",
                    ]
                )
        click.echo(f"\nResults written to {path}")


if __name__ == "__main__":
    main()
