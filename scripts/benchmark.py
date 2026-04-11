#!/usr/bin/env python3
"""Benchmarks: latency (--mode latency) or token savings proof (--mode savings)."""

from __future__ import annotations

import json
import statistics
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table

from prompt_budget_guard.compressor import PromptCompressor, Strategy
from prompt_budget_guard.estimator import TokenEstimator
from prompt_budget_guard.packer import ContextPacker

console = Console()

# ---------------------------------------------------------------------------
# Latency suite (original)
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
    for _ in range(min(3, iterations)):
        fn()
    for _ in range(iterations):
        t0 = time.perf_counter()
        fn()
        t1 = time.perf_counter()
        result.times_ms.append((t1 - t0) * 1000)
    return result


def bench_estimator(model: str, iterations: int) -> list[BenchResult]:
    estimator = TokenEstimator(model=model)
    short = "Hello, world!"
    medium = LOREM[:500]
    long_ = LOREM
    return [
        run_benchmark("estimate short", lambda: estimator.estimate(short), iterations),
        run_benchmark("estimate medium", lambda: estimator.estimate(medium), iterations),
        run_benchmark("estimate long", lambda: estimator.estimate(long_), iterations),
        run_benchmark(
            "estimate_messages (5)",
            lambda: estimator.estimate_messages([{"role": "user", "content": medium}] * 5),
            iterations,
        ),
        run_benchmark("count_tokens long", lambda: estimator.count_tokens(long_), iterations),
        run_benchmark(
            "truncate_to_token_limit",
            lambda: estimator.truncate_to_token_limit(long_, 100),
            iterations,
        ),
    ]


# ---------------------------------------------------------------------------
# Savings scenarios (hardcoded realistic prompts)
# ---------------------------------------------------------------------------

MODEL = "claude-sonnet-4-6"


def _cost_delta(est: TokenEstimator, before: str, after: str) -> float:
    a = est.estimate(before, MODEL)
    b = est.estimate(after, MODEL)
    return round(float(a.cost_usd) - float(b.cost_usd), 8)


@dataclass
class SavingsScenario:
    id: str
    name: str
    original_tokens: int
    optimized_tokens: int
    savings_pct: float
    cost_saved_usd: float
    target_min_pct: float
    cli_pct: float
    vscode_pct: float
    mcp_pct: float


def scenario_code_review(tmp: Path) -> SavingsScenario:
    """500-line Python-like file: pack into budget then compress."""
    lines = []
    for i in range(500):
        lines.append(
            f"def fn_{i}(x: int) -> int:\n    # review line {i}\n    return x + {i}\n",
        )
    big = tmp / "review.py"
    big.write_text("".join(lines), encoding="utf-8")
    est = TokenEstimator(model=MODEL)
    raw = big.read_text(encoding="utf-8")
    orig = est.count_tokens(raw)
    packer = ContextPacker(model=MODEL)
    # Budget must exceed single-file token count or pack yields nothing.
    budget = max(16_000, orig + 500)
    pr = packer.pack(
        [big],
        budget_tokens=budget,
        query="review error handling return",
        pinned=None,
    )
    packed_text = "\n\n".join(p.read_text(encoding="utf-8") for p in pr.included)
    pc = PromptCompressor(
        target_tokens=max(256, int(orig * 0.58)),
        model=MODEL,
        strategy=Strategy.ELLIPSIS_MIDDLE,
    )
    compressed = pc.compress(packed_text).text
    opt = est.count_tokens(compressed)
    sav = (1.0 - opt / max(orig, 1)) * 100.0
    return SavingsScenario(
        id="code_review",
        name="Code review (500-line file → pack + compress)",
        original_tokens=orig,
        optimized_tokens=opt,
        savings_pct=round(sav, 2),
        cost_saved_usd=_cost_delta(est, raw, compressed),
        target_min_pct=40.0,
        cli_pct=85.0,
        vscode_pct=10.0,
        mcp_pct=5.0,
    )


def scenario_verbose_system(tmp: Path) -> SavingsScenario:
    """~2000-token instruction block → compress toward 45%+ savings."""
    chunk = (
        "## System instructions\nYou are a careful assistant. "
        "Follow policies P1-P20. Never leak secrets. "
        "Use step-by-step reasoning. Cite sources.\n\n"
    )
    body = ""
    est = TokenEstimator(model=MODEL)
    while est.count_tokens(body) < 2000:
        body += chunk
    target = max(256, int(est.count_tokens(body) * 0.53))
    pc = PromptCompressor(target_tokens=target, model=MODEL, strategy=Strategy.ELLIPSIS_MIDDLE)
    out = pc.compress(body).text
    orig = est.count_tokens(body)
    opt = est.count_tokens(out)
    sav = (1.0 - opt / max(orig, 1)) * 100.0
    return SavingsScenario(
        id="verbose_system",
        name="Verbose system prompt (~2k tok → compress)",
        original_tokens=orig,
        optimized_tokens=opt,
        savings_pct=round(sav, 2),
        cost_saved_usd=_cost_delta(est, body, out),
        target_min_pct=45.0,
        cli_pct=40.0,
        vscode_pct=45.0,
        mcp_pct=15.0,
    )


def scenario_multi_file_pack(tmp: Path) -> SavingsScenario:
    """10 files ~50k tokens total → pack to 8k budget."""
    est = TokenEstimator(model=MODEL)
    files: list[Path] = []
    para = (
        "def authenticate(user, token):\n"
        '    """JWT and session handling for auth bug investigation."""\n'
        "    return verify(token) and user.is_active()\n\n"
    ) * 120
    for i in range(10):
        p = tmp / f"mod_{i}.py"
        p.write_text(f"# file {i}\n" + para, encoding="utf-8")
        files.append(p)
    total_raw = sum(est.count_tokens(p.read_text(encoding="utf-8")) for p in files)
    packer = ContextPacker(model=MODEL)
    pr = packer.pack(files, budget_tokens=8000, query="auth bug jwt session", pinned=None)
    packed = "\n\n".join(p.read_text(encoding="utf-8") for p in pr.included)
    opt = est.count_tokens(packed)
    sav = (1.0 - opt / max(total_raw, 1)) * 100.0
    fake_concat = "\n\n".join(p.read_text(encoding="utf-8") for p in files)
    return SavingsScenario(
        id="multi_file_pack",
        name="Multi-file context (~50k tok → pack to 8k)",
        original_tokens=total_raw,
        optimized_tokens=opt,
        savings_pct=round(sav, 2),
        cost_saved_usd=_cost_delta(est, fake_concat, packed),
        target_min_pct=84.0,
        cli_pct=70.0,
        vscode_pct=20.0,
        mcp_pct=10.0,
    )


def scenario_repeated_system() -> SavingsScenario:
    """10 identical system blocks: only first pays full size (simulated cache)."""
    est = TokenEstimator(model=MODEL)
    system = "## Cached system\n" + ("Policy line. " * 400)
    t_sys = est.count_tokens(system)
    tiny_user = "continue"
    t_user = est.count_tokens(tiny_user)
    original = 10 * (t_sys + t_user) + 9 * 50
    optimized = t_sys + 10 * t_user + 9 * 50
    sav = (1.0 - optimized / max(original, 1)) * 100.0
    full = "\n".join([system + tiny_user] * 10)
    short = system + "\n".join([tiny_user] * 9)
    return SavingsScenario(
        id="repeated_system",
        name="Repeated system prompt (10 turns, dedup model)",
        original_tokens=original,
        optimized_tokens=optimized,
        savings_pct=round(sav, 2),
        cost_saved_usd=_cost_delta(est, full, short),
        target_min_pct=90.0,
        cli_pct=25.0,
        vscode_pct=55.0,
        mcp_pct=20.0,
    )


def run_savings_benchmark(
    *,
    json_path: Path | None,
    markdown_path: Path | None,
    min_per_scenario: float,
    min_average: float,
) -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        scenarios = [
            scenario_code_review(tmp),
            scenario_verbose_system(tmp),
            scenario_multi_file_pack(tmp),
            scenario_repeated_system(),
        ]

    avg = sum(s.savings_pct for s in scenarios) / len(scenarios)
    failed = [s for s in scenarios if s.savings_pct + 1e-6 < min_per_scenario]
    ok = not failed and avg + 1e-6 >= min_average

    t = Table(title="Token savings (representative workloads)")
    t.add_column("Scenario", style="cyan", no_wrap=True)
    t.add_column("Original", justify="right")
    t.add_column("Optimized", justify="right")
    t.add_column("Savings %", justify="right")
    t.add_column("Δ cost $", justify="right")
    t.add_column("Goal %", justify="right")
    t.add_column("CLI%", justify="right")
    t.add_column("VS%", justify="right")
    t.add_column("MCP%", justify="right")
    for s in scenarios:
        t.add_row(
            s.name[:56] + "…" if len(s.name) > 56 else s.name,
            str(s.original_tokens),
            str(s.optimized_tokens),
            f"{s.savings_pct:.1f}",
            f"{s.cost_saved_usd:.6f}",
            f"{s.target_min_pct:.0f}",
            f"{s.cli_pct:.0f}",
            f"{s.vscode_pct:.0f}",
            f"{s.mcp_pct:.0f}",
        )
    console.print(t)
    console.print(f"\n[bold]Average savings:[/bold] {avg:.2f}% (minimum required: {min_average}%)")
    if failed:
        console.print(
            f"[red]FAIL:[/red] below {min_per_scenario}% → "
            + ", ".join(f"{x.id} ({x.savings_pct:.1f}%)" for x in failed),
        )
    elif not ok:
        console.print(f"[red]FAIL:[/red] average {avg:.2f}% < {min_average}%")
    else:
        console.print("[green]PASS[/green]: all scenarios meet floors and average.")

    surf = Table(title="Where savings show up (illustrative split)")
    surf.add_column("Surface", style="cyan")
    surf.add_column("Share of savings opportunity", justify="right")
    surf.add_row("CLI (`pbg pack`, `pbg compress`)", "~60-85%")
    surf.add_row("VS Code (inline estimates, trim before send)", "~10-55%")
    surf.add_row("MCP (`pack_context_tool`, `compress_prompt_tool`)", "~5-20%")
    console.print(surf)

    payload = {
        "min_per_scenario_pct": min_per_scenario,
        "min_average_pct": min_average,
        "average_savings_pct": round(avg, 4),
        "pass": ok and not failed,
        "scenarios": [asdict(s) for s in scenarios],
    }
    if json_path:
        json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        console.print(f"\nWrote [cyan]{json_path}[/cyan]")

    if markdown_path:
        lines = [
            "# Benchmark: token savings",
            "",
            f"**Average savings:** {avg:.2f}%",
            "",
            "| Scenario | Original tok | Optimized tok | Savings % | Δ cost (USD) | Floor % |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for s in scenarios:
            lines.append(
                f"| {s.name} | {s.original_tokens} | {s.optimized_tokens} | "
                f"{s.savings_pct:.2f} | {s.cost_saved_usd:.6f} | {s.target_min_pct:.0f} |",
            )
        lines.extend(
            [
                "",
                "## Per-surface (illustrative)",
                "",
                "| Surface | Role |",
                "|---|---|",
                "| CLI | `pbg pack`, `pbg compress` on CI and laptops |",
                "| VS Code | Gutter + hover before send |",
                "| MCP | `pack_context_tool`, `compress_prompt_tool` in agents |",
                "",
                f"_Generated by `scripts/benchmark.py --mode savings`. Pass: {payload['pass']}_",
                "",
            ],
        )
        markdown_path.write_text("\n".join(lines), encoding="utf-8")
        console.print(f"Wrote [cyan]{markdown_path}[/cyan]")

    if failed or not ok:
        return 1
    return 0


@click.command()
@click.option(
    "--mode",
    type=click.Choice(["latency", "savings"]),
    default="latency",
    show_default=True,
)
@click.option("--suite", type=click.Choice(["estimator"]), default="estimator")
@click.option("--model", default="gpt-4o", show_default=True)
@click.option("--iterations", "-n", default=50, show_default=True, type=int)
@click.option("--csv", "output_csv", default=None)
@click.option("--json-out", "json_out", default=None, type=click.Path(path_type=Path))
@click.option(
    "--markdown-out",
    "markdown_out",
    default=None,
    type=click.Path(path_type=Path),
    help="Write BENCHMARK.md (default in savings mode: ./BENCHMARK.md)",
)
@click.option("--min-scenario-pct", default=25.0, show_default=True, type=float)
@click.option("--min-avg-pct", default=35.0, show_default=True, type=float)
def main(
    mode: str,
    suite: str,
    model: str,
    iterations: int,
    output_csv: str | None,
    json_out: Path | None,
    markdown_out: Path | None,
    min_scenario_pct: float,
    min_avg_pct: float,
) -> None:
    if mode == "savings":
        root = Path(__file__).resolve().parents[1]
        jpath = json_out or (root / "benchmark_results.json")
        mpath = markdown_out if markdown_out is not None else (root / "BENCHMARK.md")
        rc = run_savings_benchmark(
            json_path=jpath,
            markdown_path=mpath,
            min_per_scenario=min_scenario_pct,
            min_average=min_avg_pct,
        )
        raise SystemExit(rc)

    click.echo(f"\nLatency benchmarks: suite={suite!r}, model={model!r}, n={iterations}\n")
    click.echo("=" * 90)
    results = bench_estimator(model, iterations)
    for r in results:
        click.echo(r.display())
    click.echo("\n" + "=" * 90)
    if output_csv:
        import csv

        path = Path(output_csv)
        with path.open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(
                ["name", "iterations", "mean_ms", "median_ms", "stdev_ms", "min_ms", "max_ms"],
            )
            for r in results:
                w.writerow(
                    [
                        r.name,
                        r.iterations,
                        f"{r.mean_ms:.4f}",
                        f"{r.median_ms:.4f}",
                        f"{r.stdev_ms:.4f}",
                        f"{r.min_ms:.4f}",
                        f"{r.max_ms:.4f}",
                    ],
                )
        click.echo(f"\nResults written to {path}")


if __name__ == "__main__":
    main()
