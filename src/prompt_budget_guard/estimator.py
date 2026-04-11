"""Token estimation, cost calculation, and model comparison for LLM prompts.

Pricing is sourced from the LiteLLM upstream pricing JSON and cached on disk
for 2 days.  The cache is refreshed automatically on first access after it
expires, or explicitly via :func:`refresh_pricing`.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import tiktoken

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Hardcoded fallback pricing (per 1 M tokens, USD)
# ---------------------------------------------------------------------------

PRICING: dict[str, dict[str, float]] = {
    "haiku": {"in": 0.80, "out": 4.0},
    "sonnet": {"in": 3.0, "out": 15.0},
    "opus": {"in": 15.0, "out": 75.0},
}

# Full model name → family for cost lookups
_MODEL_FAMILY: dict[str, str] = {
    "claude-haiku-4-5-20251001": "haiku",
    "claude-3-5-haiku-20241022": "haiku",
    "claude-3-haiku-20240307": "haiku",
    "claude-sonnet-4-6": "sonnet",
    "claude-3-5-sonnet-20241022": "sonnet",
    "claude-3-5-sonnet-20240620": "sonnet",
    "claude-3-sonnet-20240229": "sonnet",
    "claude-opus-4-6": "opus",
    "claude-3-opus-20240229": "opus",
}

# Context window sizes (tokens)
CONTEXT_WINDOWS: dict[str, int] = {
    "claude-haiku-4-5-20251001": 200_000,
    "claude-3-5-haiku-20241022": 200_000,
    "claude-3-haiku-20240307": 200_000,
    "claude-sonnet-4-6": 200_000,
    "claude-3-5-sonnet-20241022": 200_000,
    "claude-3-5-sonnet-20240620": 200_000,
    "claude-3-sonnet-20240229": 200_000,
    "claude-opus-4-6": 200_000,
    "claude-3-opus-20240229": 200_000,
    "gpt-4o": 128_000,
    "gpt-4o-mini": 128_000,
    "gpt-4-turbo": 128_000,
    "gpt-4": 8_192,
    "gpt-3.5-turbo": 16_385,
    "o1": 200_000,
    "o1-mini": 128_000,
}

# ---------------------------------------------------------------------------
# Pricing cache constants
# ---------------------------------------------------------------------------

_PRICING_CACHE_PATH: Path = (
    Path.home() / ".cache" / "prompt-budget-guard" / "pricing.json"
)
_PRICING_TTL: timedelta = timedelta(days=2)
_LITELLM_PRICING_URL: str = (
    "https://raw.githubusercontent.com/BerriAI/litellm/main/"
    "model_prices_and_context_window.json"
)


# ---------------------------------------------------------------------------
# Cache helpers
# ---------------------------------------------------------------------------


def _load_pricing_cache() -> dict[str, Any] | None:
    """Load the on-disk pricing cache.

    Returns:
        Parsed cache dict, or ``None`` if the file is missing or corrupt.
    """
    if not _PRICING_CACHE_PATH.exists():
        return None
    try:
        with _PRICING_CACHE_PATH.open() as fh:
            data: dict[str, Any] = json.load(fh)
        if "updated_at" not in data or "pricing" not in data:
            return None
        return data
    except (json.JSONDecodeError, OSError):
        return None


def _is_stale(cache: dict[str, Any]) -> bool:
    """Return ``True`` if *cache* was written more than :data:`_PRICING_TTL` ago.

    Args:
        cache: A cache dict as returned by :func:`_load_pricing_cache`.

    Returns:
        Boolean staleness flag.
    """
    try:
        updated_at = datetime.fromisoformat(cache["updated_at"])
        if updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=timezone.utc)
        return datetime.now(tz=timezone.utc) - updated_at > _PRICING_TTL
    except (KeyError, ValueError):
        return True


def _parse_litellm_pricing(raw: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Extract Claude model pricing from the LiteLLM pricing JSON.

    Converts per-token costs to per-1M-token USD and adds family-level keys
    (``"haiku"``, ``"sonnet"``, ``"opus"``).

    Args:
        raw: The parsed JSON dict from the LiteLLM pricing endpoint.

    Returns:
        Pricing dict keyed by both full model name and family name.
    """
    pricing: dict[str, dict[str, float]] = {}

    for model_name, attrs in raw.items():
        if not isinstance(attrs, dict):
            continue
        if "input_cost_per_token" not in attrs:
            continue
        if not model_name.startswith("claude"):
            continue

        in_m = float(attrs["input_cost_per_token"]) * 1_000_000
        out_key = "output_cost_per_token"
        out_m = float(attrs.get(out_key, attrs["input_cost_per_token"])) * 1_000_000
        pricing[model_name] = {"in": round(in_m, 4), "out": round(out_m, 4)}

    # Build family-level entries from the newest model in each family.
    # A later model has a lexicographically larger date suffix, so max() works.
    family_latest: dict[str, str] = {}
    for model_name in pricing:
        lower = model_name.lower()
        for family in ("haiku", "sonnet", "opus"):
            if family in lower:
                if family not in family_latest or model_name > family_latest[family]:
                    family_latest[family] = model_name

    result: dict[str, dict[str, float]] = {}
    for family, latest_name in family_latest.items():
        result[family] = pricing[latest_name]
    result.update(pricing)

    return result


# ---------------------------------------------------------------------------
# Public pricing API
# ---------------------------------------------------------------------------


def refresh_pricing(*, force: bool = False) -> dict[str, dict[str, float]]:
    """Fetch the latest Claude pricing from LiteLLM and update the on-disk cache.

    This is the explicit "run the job now" entry-point.  The automatic path is
    :func:`get_pricing`, which calls this when the cache is stale.

    Args:
        force: Re-fetch and overwrite even if the cache is still fresh.

    Returns:
        Updated pricing dict keyed by model family and full model name.
        All values are USD per 1 million tokens.

    Note:
        On network failure the function logs a warning and returns whichever of
        (stale cache, :data:`PRICING` fallback) is available, so callers always
        receive a usable result.
    """
    if not force:
        cache = _load_pricing_cache()
        if cache is not None and not _is_stale(cache):
            return cache["pricing"]  # type: ignore[return-value]

    logger.info("Fetching latest pricing from %s", _LITELLM_PRICING_URL)

    try:
        req = urllib.request.Request(
            _LITELLM_PRICING_URL,
            headers={"User-Agent": "prompt-budget-guard/0.1"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw: dict[str, Any] = json.loads(resp.read().decode())

        pricing = _parse_litellm_pricing(raw)

        # Guarantee all three baseline families are always present
        for family, costs in PRICING.items():
            pricing.setdefault(family, costs)

        # Persist
        _PRICING_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        cache_data: dict[str, Any] = {
            "updated_at": datetime.now(tz=timezone.utc).isoformat(),
            "source": _LITELLM_PRICING_URL,
            "pricing": pricing,
        }
        with _PRICING_CACHE_PATH.open("w") as fh:
            json.dump(cache_data, fh, indent=2)

        logger.info("Pricing cache updated (%d models) at %s", len(pricing), _PRICING_CACHE_PATH)
        return pricing

    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        logger.warning("Pricing fetch failed (%s). Falling back to cached/hardcoded data.", exc)
        cache = _load_pricing_cache()
        if cache is not None:
            return cache["pricing"]  # type: ignore[return-value]
        return dict(PRICING)


def get_pricing() -> dict[str, dict[str, float]]:
    """Return current pricing, auto-refreshing the cache if it is stale (>2 days).

    On the first call after the TTL expires the cache is transparently updated
    from the upstream LiteLLM JSON.  On network failure the stale cache (or the
    hardcoded :data:`PRICING` constant) is used so the library works offline.

    Returns:
        Pricing dict keyed by model family and full model name.
        All costs are USD per 1 million tokens, e.g.::

            {"sonnet": {"in": 3.0, "out": 15.0}, "claude-sonnet-4-6": {...}, ...}
    """
    cache = _load_pricing_cache()
    if cache is None or _is_stale(cache):
        return refresh_pricing()
    return cache["pricing"]  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# EstimateResult
# ---------------------------------------------------------------------------


@dataclass
class EstimateResult:
    """The result of a single token-count and cost estimation."""

    tokens: int
    """Number of tokens in the prompt according to the cl100k_base tokeniser."""

    cost_usd: float
    """Estimated input-only cost in USD at the model's current per-token rate."""

    window_pct: float
    """Percentage of the model's context window consumed by this prompt (0–100)."""

    model: str
    """The model identifier used for the estimate."""


# ---------------------------------------------------------------------------
# TokenEstimator
# ---------------------------------------------------------------------------


class TokenEstimator:
    """Estimates token counts and USD input costs for arbitrary prompts.

    Pricing data is fetched from LiteLLM's community-maintained pricing JSON
    and cached on disk for 2 days.  A manual refresh is available via
    :func:`refresh_pricing`.

    Example::

        estimator = TokenEstimator()
        result = estimator.estimate("Summarise this document…", model="claude-sonnet-4-6")
        print(f"{result.tokens} tokens, ${result.cost_usd:.6f}, {result.window_pct:.2f}% of window")

        comparison = estimator.compare_models("Hello, world!")
        for model, r in comparison.items():
            print(model, r.cost_usd)
    """

    def __init__(self, *, encoding: str = "cl100k_base") -> None:
        """
        Args:
            encoding: The tiktoken encoding name used for token counting.
                ``cl100k_base`` is a good approximation for Claude models.
        """
        self._enc: tiktoken.Encoding = tiktoken.get_encoding(encoding)

    def estimate(self, prompt: str, model: str) -> EstimateResult:
        """Estimate the token count and input cost for *prompt* on *model*.

        Args:
            prompt: The raw prompt text to analyse.
            model: A full model identifier (e.g. ``"claude-sonnet-4-6"``) or a
                family alias (``"sonnet"``, ``"haiku"``, ``"opus"``).

        Returns:
            :class:`EstimateResult` containing token count, estimated input cost
            in USD, and context window utilisation as a percentage.
        """
        tokens = len(self._enc.encode(prompt))
        pricing = get_pricing()
        costs = self._resolve_costs(model, pricing)
        cost_usd = (tokens / 1_000_000) * costs["in"]
        window = CONTEXT_WINDOWS.get(model) or self._infer_window(model)
        window_pct = round(tokens / window * 100, 4) if window else 0.0

        return EstimateResult(
            tokens=tokens,
            cost_usd=round(cost_usd, 8),
            window_pct=window_pct,
            model=model,
        )

    def compare_models(self, prompt: str) -> dict[str, EstimateResult]:
        """Compare token count, cost, and window usage across all known Claude models.

        Runs :meth:`estimate` for every model present in the current pricing
        table, which includes both family-level keys (``"sonnet"``) and full
        model names (``"claude-sonnet-4-6"``).

        Args:
            prompt: The prompt text to compare across models.

        Returns:
            Dict mapping each model/family name to its :class:`EstimateResult`.
            Models that cannot be priced are silently skipped.
        """
        pricing = get_pricing()
        results: dict[str, EstimateResult] = {}
        for model_name in pricing:
            try:
                results[model_name] = self.estimate(prompt, model_name)
            except Exception as exc:
                logger.debug("Skipping model %r during compare_models: %s", model_name, exc)
        return results

    def count_tokens(self, text: str) -> int:
        """Return the raw token count for *text* without any cost calculation.

        Args:
            text: Arbitrary text to tokenise.

        Returns:
            Integer token count.
        """
        return len(self._enc.encode(text))

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_costs(
        model: str, pricing: dict[str, dict[str, float]]
    ) -> dict[str, float]:
        """Look up per-1M-token costs for *model*.

        Resolution order:
        1. Exact key match in *pricing*.
        2. Family substring match (``"haiku"``, ``"sonnet"``, ``"opus"``).
        3. Sonnet pricing as a safe default.

        Args:
            model: Model name or alias.
            pricing: Current pricing dict as returned by :func:`get_pricing`.

        Returns:
            Dict with ``"in"`` and ``"out"`` float keys (USD per 1M tokens).
        """
        if model in pricing:
            return pricing[model]
        lower = model.lower()
        for family in ("haiku", "sonnet", "opus"):
            if family in lower and family in pricing:
                return pricing[family]
        return pricing.get("sonnet", PRICING["sonnet"])

    @staticmethod
    def _infer_window(model: str) -> int:
        """Guess the context window size for an unrecognised *model* name.

        Args:
            model: Model identifier not present in :data:`CONTEXT_WINDOWS`.

        Returns:
            A conservative integer token limit.
        """
        lower = model.lower()
        if "claude" in lower:
            return 200_000
        if "gpt-4" in lower:
            return 128_000
        return 16_384


# ---------------------------------------------------------------------------
# CLI entry-point  (pbg-pricing)
# ---------------------------------------------------------------------------


def pricing_cli() -> None:
    """CLI entry-point: fetch the latest Claude pricing and update the cache.

    Run via ``pbg-pricing`` (installed script) or ``python -m
    prompt_budget_guard.estimator``.  Prints the refreshed pricing table and
    the path of the updated cache file.

    Exits with code 1 on network failure (stale/fallback data is still used).
    """
    import sys

    print("Fetching latest pricing from LiteLLM upstream…")
    try:
        pricing = refresh_pricing(force=True)
        print(f"Cache updated: {_PRICING_CACHE_PATH}\n")
        print(f"{'Model':<45} {'Input $/1M':>12} {'Output $/1M':>13}")
        print("-" * 72)
        for name, costs in sorted(pricing.items()):
            in_c = costs.get("in", 0.0)
            out_c = costs.get("out", 0.0)
            print(f"{name:<45} {in_c:>12.4f} {out_c:>13.4f}")
        sys.exit(0)
    except Exception as exc:
        print(f"ERROR: pricing fetch failed – {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    pricing_cli()
