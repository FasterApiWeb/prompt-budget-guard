#!/usr/bin/env python3
"""Scrape Anthropic public API pricing and refresh ``core/pricing.toml``.

Fetches https://www.anthropic.com/pricing, extracts advertised API rates for
the flagship Claude models (Haiku 4.5, Sonnet 4.6, Opus 4.6), merges them into
the existing TOML (preserving non-Anthropic rows such as OpenAI), prints a
unified diff, and optionally writes the file.
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, cast

ANTHROPIC_PRICING_URL = "https://www.anthropic.com/pricing"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# Heading text on the pricing page -> TOML [models.*] key
API_MODEL_MAP: dict[str, str] = {
    "Haiku 4.5": "claude-haiku-4-5",
    "Sonnet 4.6": "claude-sonnet-4-6",
    "Opus 4.6": "claude-opus-4-6",
}


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _pricing_path() -> Path:
    return _repo_root() / "core" / "pricing.toml"


def _fetch_html(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _parse_api_rates(html: str) -> dict[str, tuple[float, float]]:
    """Return model_key -> (input_per_1m, output_per_1m) from page HTML.

    The Webflow pricing cards expose amounts as ``<span data-value="…">``.
    """
    out: dict[str, tuple[float, float]] = {}
    for heading, key in API_MODEL_MAP.items():
        h3 = re.search(rf"<h3[^>]*>\s*{re.escape(heading)}\s*</h3>", html, re.IGNORECASE)
        if not h3:
            raise RuntimeError(f"Could not find pricing card heading {heading!r}")
        block = html[h3.end() : h3.end() + 8000]
        inp_m = re.search(
            r"tokens_main_label[^>]*>\s*Input\s*</div>.*?data-value=\"([\d.]+)\"",
            block,
            re.DOTALL | re.IGNORECASE,
        )
        out_m = re.search(
            r"tokens_main_label[^>]*>\s*Output\s*</div>.*?data-value=\"([\d.]+)\"",
            block,
            re.DOTALL | re.IGNORECASE,
        )
        if not inp_m or not out_m:
            raise RuntimeError(f"Could not parse Input/Output data-value for {heading!r}")
        out[key] = (float(inp_m.group(1)), float(out_m.group(1)))
    return out


def _load_models_table(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"models": {}}
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    models = data.get("models")
    if not isinstance(models, dict):
        return {"models": {}}
    return {"models": dict(models)}


def _format_models_toml(models: dict[str, Any]) -> str:
    lines = [
        "# API pricing (USD per 1 million tokens) and context windows.",
        "# Source of truth for the repository; bundled into the wheel via Hatch force-include.",
        "# Updated manually or by scripts/update_pricing.py (Anthropic public pricing page).",
        "",
    ]
    for name in sorted(models.keys(), key=str.lower):
        block = models[name]
        if not isinstance(block, dict):
            continue
        lines.append(f"[models.{name}]")
        row = dict(block)
        cw = row.pop("context_window", None)
        # Emit canonical keys first
        if "input_per_1m" in row and "output_per_1m" in row:
            lines.append(f"input_per_1m = {row['input_per_1m']}")
            lines.append(f"output_per_1m = {row['output_per_1m']}")
        elif "in" in row and "out" in row:
            lines.append(f"input_per_1m = {row['in']}")
            lines.append(f"output_per_1m = {row['out']}")
        if cw is not None:
            lines.append(f"context_window = {int(cw)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write core/pricing.toml when the content changes (default: dry-run).",
    )
    args = parser.parse_args()

    path = _pricing_path()
    try:
        html = _fetch_html(ANTHROPIC_PRICING_URL)
    except (urllib.error.URLError, OSError) as exc:
        print(f"ERROR: failed to fetch {ANTHROPIC_PRICING_URL}: {exc}", file=sys.stderr)
        return 2

    try:
        scraped = _parse_api_rates(html)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 3

    data = _load_models_table(path)
    models: dict[str, Any] = cast(dict[str, Any], data["models"])
    for key, (inp, otp) in scraped.items():
        prev = models.get(key)
        cw = prev.get("context_window", 200_000) if isinstance(prev, dict) else 200_000
        models[key] = {
            "input_per_1m": inp,
            "output_per_1m": otp,
            "context_window": int(cw),
        }

    # Keep short family aliases aligned with the latest Claude API rows.
    if "claude-haiku-4-5" in models:
        models["haiku"] = dict(models["claude-haiku-4-5"])
    if "claude-sonnet-4-6" in models:
        models["sonnet"] = dict(models["claude-sonnet-4-6"])
    if "claude-opus-4-6" in models:
        models["opus"] = dict(models["claude-opus-4-6"])

    new_text = _format_models_toml(models)
    old_text = path.read_text(encoding="utf-8") if path.exists() else ""

    diff = difflib.unified_diff(
        old_text.splitlines(keepends=True),
        new_text.splitlines(keepends=True),
        fromfile=str(path),
        tofile=str(path),
    )
    diff_lines = list(diff)
    if diff_lines:
        sys.stdout.writelines(diff_lines)
    else:
        print("No changes (scraped values match current file).")

    if args.write and diff_lines:
        path.write_text(new_text, encoding="utf-8")
        print(f"Wrote {path}", file=sys.stderr)

    # Signal to CI whether a PR is needed
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
