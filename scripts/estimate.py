#!/usr/bin/env python3
"""Standalone prompt cost estimator — no dependencies beyond tiktoken.

Usage:
    python estimate.py "your prompt text here"
    python estimate.py --file path/to/prompt.txt
    python estimate.py --stdin
    python estimate.py --compare
    python estimate.py "text" --json

Exit codes:
    0  ok       (window usage ≤ 50%)
    1  warning  (window usage > 50%)
    2  critical (window usage > 80%)
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Auto-install tiktoken if missing
# ---------------------------------------------------------------------------

try:
    import tiktoken  # type: ignore[import]
except ImportError:
    print("tiktoken not found — installing...", file=sys.stderr)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "tiktoken", "-q"])
    import tiktoken  # type: ignore[import]

# ---------------------------------------------------------------------------
# Hardcoded pricing fallbacks (USD per 1M tokens)
# ---------------------------------------------------------------------------

_FALLBACK_PRICING: dict[str, dict[str, float | int]] = {
    "haiku":  {"input_per_1m": 0.80,  "output_per_1m": 4.00,  "context_window": 200_000},
    "sonnet": {"input_per_1m": 3.00,  "output_per_1m": 15.00, "context_window": 200_000},
    "opus":   {"input_per_1m": 15.00, "output_per_1m": 75.00, "context_window": 200_000},
}

_DISPLAY_NAMES = {"haiku": "Haiku", "sonnet": "Sonnet", "opus": "Opus"}

# Estimated output tokens as a fraction of input tokens.
# At the standard Claude 1:5 input/output price ratio, 10% output tokens ≈ 50% of input cost.
_OUTPUT_RATIO = 0.10

# Window-utilisation thresholds
_WARN_PCT     = 50.0  # exit code 1
_CRITICAL_PCT = 80.0  # exit code 2

# ---------------------------------------------------------------------------
# Pricing loader (TOML → fallback)
# ---------------------------------------------------------------------------


def _load_pricing() -> dict[str, dict[str, float | int]]:
    """Load the three canonical families from pricing.toml, falling back to hardcoded values."""
    script_dir = Path(__file__).resolve().parent
    candidates = [
        script_dir / ".." / "references" / "pricing.toml",
        script_dir / ".." / "core" / "pricing.toml",
    ]

    for candidate in candidates:
        path = candidate.resolve()
        if not path.is_file():
            continue
        try:
            if sys.version_info >= (3, 11):
                import tomllib
            else:
                try:
                    import tomllib  # type: ignore[import,no-redef]
                except ImportError:
                    import tomli as tomllib  # type: ignore[import,no-redef]

            with path.open("rb") as fh:
                data = tomllib.load(fh)

            models: dict = data.get("models", {})
            parsed: dict[str, dict[str, float | int]] = {}
            for name, row in models.items():
                if not isinstance(row, dict):
                    continue
                if "input_per_1m" not in row or "output_per_1m" not in row:
                    continue
                parsed[str(name)] = {
                    "input_per_1m":   float(row["input_per_1m"]),
                    "output_per_1m":  float(row["output_per_1m"]),
                    "context_window": int(row.get("context_window", 200_000)),
                }

            result: dict[str, dict[str, float | int]] = {}
            for family in ("haiku", "sonnet", "opus"):
                if family in parsed:
                    result[family] = parsed[family]

            if len(result) == 3:
                return result

        except Exception:
            pass  # fall through to next candidate or fallback

    return {k: dict(v) for k, v in _FALLBACK_PRICING.items()}


# ---------------------------------------------------------------------------
# Token counting
# ---------------------------------------------------------------------------

# Approximate tokens-per-character for English text when tiktoken encoding
# data cannot be fetched (e.g. air-gapped or restricted network environments).
_CHARS_PER_TOKEN = 4.0


def _count_tokens(text: str) -> int:
    """Count tokens using tiktoken; fall back to character-ratio on network error."""
    try:
        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text))
    except Exception:
        # Encoding data unavailable (network restricted). Use ~4 chars/token heuristic.
        approx = max(1, round(len(text) / _CHARS_PER_TOKEN))
        print(
            f"[warn] tiktoken encoding unavailable; using ~{_CHARS_PER_TOKEN:.0f} chars/token"
            f" approximation ({approx} tokens).",
            file=sys.stderr,
        )
        return approx


# ---------------------------------------------------------------------------
# Cost calculation
# ---------------------------------------------------------------------------


def _calculate(
    tokens: int,
    pricing: dict[str, dict[str, float | int]],
) -> dict[str, dict]:
    results: dict[str, dict] = {}
    for family in ("haiku", "sonnet", "opus"):
        p = pricing[family]
        input_rate  = float(p["input_per_1m"])
        output_rate = float(p["output_per_1m"])
        context_window = int(p["context_window"])

        input_cost  = tokens * input_rate  / 1_000_000
        # Use exact float arithmetic to preserve the x.5-of-input relationship
        output_cost = tokens * _OUTPUT_RATIO * output_rate / 1_000_000

        window_pct = tokens / context_window * 100 if context_window else 0.0

        if window_pct >= _CRITICAL_PCT:
            warning = "critical"
        elif window_pct >= _WARN_PCT:
            warning = "warning"
        else:
            warning = "ok"

        results[family] = {
            "input_cost":     input_cost,
            "output_cost":    output_cost,
            "tokens_out_est": max(1, int(tokens * _OUTPUT_RATIO)),
            "window_pct":     window_pct,
            "warning":        warning,
            "context_window": context_window,
        }
    return results


# ---------------------------------------------------------------------------
# Table output
# ---------------------------------------------------------------------------


def _format_table(tokens: int, results: dict[str, dict]) -> str:
    lines: list[str] = []
    lines.append(f"Tokens:    {tokens:,}")

    header = (
        f"{'Model':<11}{'Input cost':<13}{'Output est.':<13}{'Window %':<11}Warning"
    )
    lines.append(header)

    for family in ("haiku", "sonnet", "opus"):
        r = results[family]
        name = _DISPLAY_NAMES[family]
        ic   = f"${r['input_cost']:.5f}"
        oc   = f"${r['output_cost']:.5f}"
        wp   = f"{r['window_pct']:.1f}%"
        warn = r["warning"].upper()
        lines.append(f"{name:<11}{ic:<13}{oc:<13}{wp:<11}{warn}")

    # Cheapest vs most expensive (by input cost)
    costs = {f: results[f]["input_cost"] for f in ("haiku", "sonnet", "opus")}
    cheapest      = min(costs, key=costs.__getitem__)
    most_expensive = max(costs, key=costs.__getitem__)
    if cheapest != most_expensive:
        savings = costs[most_expensive] - costs[cheapest]
        lines.append(
            f"Cheapest:  {_DISPLAY_NAMES[cheapest]}"
            f" \u2014 saves ${savings:.5f}"
            f" vs {_DISPLAY_NAMES[most_expensive]}"
        )

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# JSON output
# ---------------------------------------------------------------------------


def _format_json(tokens: int, results: dict[str, dict]) -> str:
    models_out: dict[str, dict] = {}
    for family in ("haiku", "sonnet", "opus"):
        r = results[family]
        models_out[family] = {
            "input_cost":     round(r["input_cost"],  8),
            "output_cost":    round(r["output_cost"], 8),
            "tokens_out_est": r["tokens_out_est"],
            "window_pct":     round(r["window_pct"],  4),
            "warning":        r["warning"],
            "context_window": r["context_window"],
        }

    costs    = {f: results[f]["input_cost"] for f in ("haiku", "sonnet", "opus")}
    cheapest = min(costs, key=costs.__getitem__)

    levels = [r["warning"] for r in results.values()]
    if "critical" in levels:
        overall = "critical"
    elif "warning" in levels:
        overall = "warning"
    else:
        overall = "ok"

    return json.dumps(
        {
            "tokens":        tokens,
            "models":        models_out,
            "cheapest":      cheapest,
            "warning_level": overall,
        }
    )


# ---------------------------------------------------------------------------
# Exit code
# ---------------------------------------------------------------------------


def _exit_code(results: dict[str, dict]) -> int:
    levels = [r["warning"] for r in results.values()]
    if "critical" in levels:
        return 2
    if "warning" in levels:
        return 1
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Estimate prompt token cost across Claude Haiku, Sonnet, and Opus.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  python estimate.py "Hello, world!"
  python estimate.py --file prompt.txt
  echo "text" | python estimate.py --stdin
  python estimate.py "text" --json
  python estimate.py --compare "text"
""",
    )
    parser.add_argument("prompt",   nargs="?",        help="Prompt text to estimate")
    parser.add_argument("--file",   "-f",              help="Read prompt from file")
    parser.add_argument("--stdin",  action="store_true", help="Read prompt from stdin")
    parser.add_argument("--compare", action="store_true",
                        help="Show all 3 models side by side (default behaviour)")
    parser.add_argument("--json",   action="store_true", help="Machine-readable JSON output")

    args = parser.parse_args()

    # Resolve input text
    if args.stdin:
        text = sys.stdin.read()
    elif args.file:
        try:
            text = Path(args.file).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"Error reading file: {exc}", file=sys.stderr)
            sys.exit(1)
    elif args.prompt:
        text = args.prompt
    else:
        parser.print_help()
        sys.exit(1)

    if not text.strip():
        print("Error: empty prompt", file=sys.stderr)
        sys.exit(1)

    pricing = _load_pricing()
    tokens  = _count_tokens(text)
    results = _calculate(tokens, pricing)

    if args.json:
        print(_format_json(tokens, results))
    else:
        print(_format_table(tokens, results))

    sys.exit(_exit_code(results))


if __name__ == "__main__":
    main()
