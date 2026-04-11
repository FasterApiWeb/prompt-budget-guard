#!/usr/bin/env python3
"""Seed 30 days of synthetic usage data for dashboard testing.

Generates realistic-looking records spread across all three surfaces
(cli, vscode, mcp), several models, and multiple projects so that
dashboard charts have enough data to render meaningfully.

Usage::

    # Default: write to usage.db in the current directory
    python scripts/seed_test_data.py

    # Custom database path and options
    python scripts/seed_test_data.py mydb.db --days 60 --seed 1234

    # Preview counts without writing
    python scripts/seed_test_data.py --dry-run
"""

from __future__ import annotations

import argparse
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Allow running from the repo root without installing the package.
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from prompt_budget_guard.tracker import UsageTracker  # noqa: E402

# ---------------------------------------------------------------------------
# Synthetic-data configuration
# ---------------------------------------------------------------------------

MODELS: list[str] = [
    "claude-haiku-4-5-20251001",
    "claude-sonnet-4-6",
    "claude-opus-4-6",
    "gpt-4o",
    "gpt-4o-mini",
]

# Rough per-surface call-volume weights (cli heavy, mcp lighter).
SURFACE_WEIGHTS: dict[str, float] = {
    "cli": 0.50,
    "vscode": 0.35,
    "mcp": 0.15,
}

PROJECTS: list[str] = [
    "assistant",
    "code-review",
    "summarizer",
    "search",
    "default",
]

# Typical (min, max) token ranges per surface to mimic real usage patterns.
SURFACE_TOKEN_RANGES: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {
    #                          (prompt_min, max)   (completion_min, max)
    "cli":     ((200,  6_000), (100, 1_500)),
    "vscode":  ((500, 12_000), (200, 3_000)),
    "mcp":     ((100,  3_000), ( 50,   800)),
}

# Model weights: cheaper models are called more often.
MODEL_WEIGHTS: list[float] = [0.30, 0.35, 0.10, 0.15, 0.10]


def _pick_surface(rng: random.Random) -> str:
    surfaces = list(SURFACE_WEIGHTS.keys())
    weights = list(SURFACE_WEIGHTS.values())
    return rng.choices(surfaces, weights=weights, k=1)[0]


def _calls_for_day(rng: random.Random) -> int:
    """Return a plausible number of API calls for a single day (5–30)."""
    # Weekday-like variation without needing real weekday logic.
    base = rng.randint(5, 20)
    spike = rng.random() < 0.1  # 10 % chance of a heavy day
    return base + (rng.randint(10, 30) if spike else 0)


def seed(
    db_path: str = "usage.db",
    *,
    days: int = 30,
    seed_val: int = 42,
    dry_run: bool = False,
    verbose: bool = False,
) -> int:
    """Insert synthetic usage records and return the total count.

    Args:
        db_path: Path to the target SQLite database file.
        days: Number of past days to generate data for.
        seed_val: Random seed for reproducibility.
        dry_run: When ``True`` print what would be inserted without writing.
        verbose: Print one line per inserted record.

    Returns:
        Total number of records inserted (or that *would* be inserted in
        dry-run mode).
    """
    rng = random.Random(seed_val)
    now = datetime.now(tz=timezone.utc).replace(hour=23, minute=59, second=59)

    rows: list[dict] = []
    for day_offset in range(days):
        day_base = now - timedelta(days=day_offset)
        n_calls = _calls_for_day(rng)
        for _ in range(n_calls):
            surface = _pick_surface(rng)
            model = rng.choices(MODELS, weights=MODEL_WEIGHTS, k=1)[0]
            project = rng.choice(PROJECTS)
            p_range, c_range = SURFACE_TOKEN_RANGES[surface]
            prompt_tokens = rng.randint(*p_range)
            completion_tokens = rng.randint(*c_range)
            ts = day_base.replace(
                hour=rng.randint(0, 23),
                minute=rng.randint(0, 59),
                second=rng.randint(0, 59),
                microsecond=0,
            )
            rows.append(
                {
                    "model": model,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "project": project,
                    "surface": surface,
                    "timestamp": ts,
                }
            )

    total = len(rows)

    if dry_run:
        surface_counts: dict[str, int] = {}
        for r in rows:
            surface_counts[r["surface"]] = surface_counts.get(r["surface"], 0) + 1
        print(f"[dry-run] Would insert {total} records over {days} days:")
        for surf, count in sorted(surface_counts.items()):
            print(f"  {surf:8s}: {count:4d} records")
        return total

    tracker = UsageTracker(db_path)
    for r in rows:
        rid = tracker.record(**r)
        if verbose:
            print(
                f"  [{r['surface']:6s}] {r['model']:30s} "
                f"in={r['prompt_tokens']:5d} out={r['completion_tokens']:4d}  id={rid}"
            )

    return total


# ---------------------------------------------------------------------------
# CLI entry-point
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "db_path",
        nargs="?",
        default="usage.db",
        help="Path to the SQLite database file (default: usage.db)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        metavar="N",
        help="Number of past days to generate data for (default: 30)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        metavar="INT",
        help="Random seed for reproducibility (default: 42)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be inserted without writing to the database",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print one line per inserted record",
    )
    args = parser.parse_args()

    total = seed(
        args.db_path,
        days=args.days,
        seed_val=args.seed,
        dry_run=args.dry_run,
        verbose=args.verbose,
    )

    if not args.dry_run:
        print(
            f"Seeded {total} records into '{args.db_path}' "
            f"({args.days} days, seed={args.seed})."
        )


if __name__ == "__main__":
    main()
