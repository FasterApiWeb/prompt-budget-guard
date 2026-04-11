"""Token estimation, cost calculation, and model comparison for LLM prompts.

Pricing is loaded from ``pricing.toml`` bundled with the package (TOML-backed,
not hardcoded).  A live refresh from LiteLLM's upstream pricing JSON can be
triggered via :func:`refresh_pricing`; the result is cached on disk for 2 days
and used in preference to the TOML baseline when available.
"""

from __future__ import annotations

import importlib.resources
import json
import logging
import sys
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

import tiktoken

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Context window sizes (tokens) — defaults; overridden by ``pricing.toml``
# ---------------------------------------------------------------------------

_DEFAULT_CONTEXT_WINDOWS: dict[str, int] = {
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

CONTEXT_WINDOWS: dict[str, int]


def _encoding_name_for_model(model: str) -> str:
    lower = model.lower()
    if "gpt-4o" in lower or "gpt-3.5" in lower or "o1" in lower:
        try:
            tiktoken.encoding_for_model(model)
            return tiktoken.encoding_for_model(model).name
        except KeyError:
            return "o200k_base"
    return "cl100k_base"


# ---------------------------------------------------------------------------
# TOML-backed base pricing (``core/pricing.toml``, force-included in the wheel)
# ---------------------------------------------------------------------------


def _normalize_model_costs(row: dict[str, Any]) -> dict[str, float]:
    """Return ``{"in": usd_per_1m, "out": usd_per_1m}`` from a TOML model table."""
    if "input_per_1m" in row and "output_per_1m" in row:
        return {
            "in": float(row["input_per_1m"]),
            "out": float(row["output_per_1m"]),
        }
    if "in" in row and "out" in row:
        return {"in": float(row["in"]), "out": float(row["out"])}
    msg = "Model pricing row must have input_per_1m/output_per_1m or in/out"
    raise ValueError(msg)


def _load_pricing_config() -> tuple[dict[str, dict[str, float]], dict[str, int]]:
    """Load ``pricing.toml``: per-model costs and optional ``context_window``."""
    # PyInstaller / wheel: bundled under ``prompt_budget_guard``. Editable: ``core/pricing.toml``.
    if getattr(sys, "frozen", False):
        ref = importlib.resources.files("prompt_budget_guard").joinpath("pricing.toml")
        with importlib.resources.as_file(ref) as path, open(path, "rb") as fh:
            data: dict[str, Any] = tomllib.load(fh)
    else:
        repo_toml = Path(__file__).resolve().parents[2] / "pricing.toml"
        if repo_toml.is_file():
            with repo_toml.open("rb") as fh:
                data = tomllib.load(fh)
        else:
            ref = importlib.resources.files("prompt_budget_guard").joinpath("pricing.toml")
            with importlib.resources.as_file(ref) as path, open(path, "rb") as fh:
                data = tomllib.load(fh)
    models = data.get("models")
    if not isinstance(models, dict):
        msg = "pricing.toml must contain a [models] table"
        raise ValueError(msg)
    costs: dict[str, dict[str, float]] = {}
    windows: dict[str, int] = {}
    for name, raw in models.items():
        if not isinstance(raw, dict):
            continue
        row = dict(raw)
        cw = row.pop("context_window", None)
        if cw is not None:
            windows[str(name)] = int(cw)
        if not row:
            continue
        costs[str(name)] = _normalize_model_costs(row)
    return costs, windows


def _build_context_windows(toml_windows: dict[str, int]) -> dict[str, int]:
    merged = dict(_DEFAULT_CONTEXT_WINDOWS)
    merged.update(toml_windows)
    return merged


_PRICING_LOAD = _load_pricing_config()
PRICING: dict[str, dict[str, float]] = _PRICING_LOAD[0]
CONTEXT_WINDOWS = _build_context_windows(_PRICING_LOAD[1])

#: Alias for callers that expect the older ``CONTEXT_LIMITS`` name.
CONTEXT_LIMITS: dict[str, int] = CONTEXT_WINDOWS

# ---------------------------------------------------------------------------
# Live pricing cache constants
# ---------------------------------------------------------------------------

_PRICING_CACHE_PATH: Path = Path.home() / ".cache" / "prompt-budget-guard" / "pricing.json"
_PRICING_TTL: timedelta = timedelta(days=2)
_LITELLM_PRICING_URL: str = (
    "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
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
            updated_at = updated_at.replace(tzinfo=UTC)
        return datetime.now(tz=UTC) - updated_at > _PRICING_TTL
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
        out_raw = attrs.get("output_cost_per_token")
        out_src = out_raw if out_raw is not None else attrs["input_cost_per_token"]
        out_m = float(out_src) * 1_000_000
        pricing[model_name] = {"in": round(in_m, 4), "out": round(out_m, 4)}

    family_latest: dict[str, str] = {}
    for model_name in pricing:
        lower = model_name.lower()
        for family in ("haiku", "sonnet", "opus"):
            if family in lower and (
                family not in family_latest or model_name > family_latest[family]
            ):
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

    Args:
        force: Re-fetch and overwrite even if the cache is still fresh.

    Returns:
        Updated pricing dict keyed by model family and full model name.
        All values are USD per 1 million tokens.

    Note:
        On network failure the function logs a warning and returns whichever of
        (stale cache, TOML :data:`PRICING` fallback) is available, so callers
        always receive a usable result.
    """
    if not force:
        cache = _load_pricing_cache()
        if cache is not None and not _is_stale(cache):
            return cast(dict[str, dict[str, float]], cache["pricing"])

    logger.info("Fetching latest pricing from %s", _LITELLM_PRICING_URL)
    try:
        req = urllib.request.Request(
            _LITELLM_PRICING_URL,
            headers={"User-Agent": "prompt-budget-guard/0.1"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw: dict[str, Any] = json.loads(resp.read().decode())

        pricing = _parse_litellm_pricing(raw)
        for family, costs in PRICING.items():
            pricing.setdefault(family, costs)

        _PRICING_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        cache_data: dict[str, Any] = {
            "updated_at": datetime.now(tz=UTC).isoformat(),
            "source": _LITELLM_PRICING_URL,
            "pricing": pricing,
        }
        with _PRICING_CACHE_PATH.open("w") as fh:
            json.dump(cache_data, fh, indent=2)

        logger.info("Pricing cache updated (%d models) at %s", len(pricing), _PRICING_CACHE_PATH)
        return pricing

    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        logger.warning("Pricing fetch failed (%s). Falling back to cached/TOML data.", exc)
        cache = _load_pricing_cache()
        if cache is not None:
            return cast(dict[str, dict[str, float]], cache["pricing"])
        return dict(PRICING)


def get_pricing() -> dict[str, dict[str, float]]:
    """Return current pricing, auto-refreshing the cache if it is stale (>2 days).

    Returns:
        Pricing dict keyed by model family and full model name.
        All costs are USD per 1 million tokens, e.g.::

            {"sonnet": {"in": 3.0, "out": 15.0}, "claude-sonnet-4-6": {...}, ...}
    """
    cache = _load_pricing_cache()
    if cache is None or _is_stale(cache):
        return refresh_pricing()
    merged: dict[str, dict[str, float]] = dict(cast(dict[str, dict[str, float]], cache["pricing"]))
    for name, costs in PRICING.items():
        merged.setdefault(name, costs)
    return merged


# ---------------------------------------------------------------------------
# Warning-level thresholds
# ---------------------------------------------------------------------------

# Checked in descending order; first match wins.
_WARNING_THRESHOLDS: tuple[tuple[float, str], ...] = (
    (90.0, "critical"),
    (70.0, "warn"),
    (0.0, "ok"),
)

# ---------------------------------------------------------------------------
# EstimationResult
# ---------------------------------------------------------------------------


@dataclass
class EstimationResult:
    """Token-count and cost estimate for a prompt (and optional message context)."""

    token_count: int
    character_count: int
    model: str
    encoding_name: str
    context_limit: int | None
    cost_usd: float
    tokens_out_est: int
    window_pct: float
    warning_level: str

    @property
    def remaining_tokens(self) -> int | None:
        if self.context_limit is None:
            return None
        return self.context_limit - self.token_count

    @property
    def utilization_pct(self) -> float | None:
        if self.context_limit is None or self.context_limit == 0:
            return None
        return self.token_count / self.context_limit

    @property
    def tokens_per_char(self) -> float:
        if self.character_count == 0:
            return 0.0
        return self.token_count / self.character_count

    @property
    def tokens_in(self) -> int:
        return self.token_count


# Backward-compatible alias
EstimateResult = EstimationResult


# ---------------------------------------------------------------------------
# TokenEstimator
# ---------------------------------------------------------------------------


class TokenEstimator:
    """Estimate token counts, costs, and context-window utilisation for LLM prompts.

    Pricing is loaded from ``pricing.toml`` (TOML-backed, not hardcoded) and
    supplemented by a live-refresh cache from LiteLLM.

    Example::

        estimator = TokenEstimator(model="claude-sonnet-4-6")
        result = estimator.estimate("Summarise this document…")
        print(
            f"{result.token_count} tokens | ${result.cost_usd:.6f} | {result.warning_level}"
        )

        all_models = estimator.compare_all_models("Hello, world!")
        for name, r in all_models.items():
            print(name, r.cost_usd, r.warning_level)
    """

    def __init__(
        self,
        *,
        model: str = "claude-sonnet-4-6",
        encoding: str | None = None,
        output_ratio: float = 0.20,
    ) -> None:
        """
        Args:
            model: Default model identifier for :meth:`estimate` when *model*
                is omitted.
            encoding: Tiktoken encoding name.  When ``None``, a reasonable default
                is chosen from *model*.
            output_ratio: Fraction of input tokens used for *tokens_out_est* in
                cost calculations.
        """
        self.model = model
        enc_name = encoding or _encoding_name_for_model(model)
        self._enc: tiktoken.Encoding = tiktoken.get_encoding(enc_name)
        self._encoding_name = enc_name
        self.output_ratio = output_ratio

    @staticmethod
    @lru_cache(maxsize=32)
    def _load_encoding(model: str) -> tiktoken.Encoding:
        return tiktoken.get_encoding(_encoding_name_for_model(model))

    def _estimate_core(
        self,
        prompt: str,
        model: str,
        *,
        context_messages: list[dict[str, str]] | None = None,
    ) -> EstimationResult:
        tokens_in = len(self._enc.encode(prompt))

        if context_messages:
            for msg in context_messages:
                tokens_in += len(self._enc.encode(str(msg.get("content", ""))))
                tokens_in += len(self._enc.encode(str(msg.get("role", ""))))
                tokens_in += 4  # per-message framing overhead

        if context_messages:
            char_count = len(prompt) + sum(
                len(str(m.get("content", ""))) for m in context_messages
            )
        else:
            char_count = len(prompt)

        tokens_out_est = max(1, int(tokens_in * self.output_ratio))

        pricing = get_pricing()
        costs = self._resolve_costs(model, pricing)
        cost_usd = round(
            (tokens_in / 1_000_000) * costs["in"] + (tokens_out_est / 1_000_000) * costs["out"],
            8,
        )

        window = CONTEXT_WINDOWS.get(model) or self._infer_window(model)
        window_pct = round(tokens_in / window * 100, 4) if window else 0.0

        warning_level = "ok"
        for threshold, level in _WARNING_THRESHOLDS:
            if window_pct >= threshold:
                warning_level = level
                break

        ctx_limit = CONTEXT_WINDOWS.get(model)

        return EstimationResult(
            token_count=tokens_in,
            character_count=char_count,
            model=model,
            encoding_name=self._encoding_name,
            context_limit=ctx_limit,
            cost_usd=cost_usd,
            tokens_out_est=tokens_out_est,
            window_pct=window_pct,
            warning_level=warning_level,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def estimate(
        self,
        prompt: str,
        model: str | None = None,
        context_messages: list[dict[str, str]] | None = None,
    ) -> EstimationResult:
        """Estimate token count and cost for *prompt* (optional *context_messages*)."""
        m = model or self.model
        return self._estimate_core(prompt, m, context_messages=context_messages)

    def estimate_messages(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        include_reply_priming: bool = True,
    ) -> EstimationResult:
        """Estimate tokens for chat *messages* (role + content + overhead each)."""
        m = model or self.model
        tokens_in = 0
        for msg in messages:
            tokens_in += len(self._enc.encode(str(msg.get("content", ""))))
            tokens_in += len(self._enc.encode(str(msg.get("role", ""))))
            tokens_in += 4
        if include_reply_priming:
            tokens_in += 3

        char_count = sum(
            len(str(msg.get("content", ""))) + len(str(msg.get("role", ""))) for msg in messages
        )

        tokens_out_est = max(1, int(tokens_in * self.output_ratio))

        pricing = get_pricing()
        costs = self._resolve_costs(m, pricing)
        cost_usd = round(
            (tokens_in / 1_000_000) * costs["in"] + (tokens_out_est / 1_000_000) * costs["out"],
            8,
        )

        window = CONTEXT_WINDOWS.get(m) or self._infer_window(m)
        window_pct = round(tokens_in / window * 100, 4) if window else 0.0

        warning_level = "ok"
        for threshold, level in _WARNING_THRESHOLDS:
            if window_pct >= threshold:
                warning_level = level
                break

        ctx_limit = CONTEXT_WINDOWS.get(m)

        return EstimationResult(
            token_count=tokens_in,
            character_count=char_count,
            model=m,
            encoding_name=self._encoding_name,
            context_limit=ctx_limit,
            cost_usd=cost_usd,
            tokens_out_est=tokens_out_est,
            window_pct=window_pct,
            warning_level=warning_level,
        )

    def compare_all_models(self, prompt: str) -> dict[str, EstimationResult]:
        """Compare token count, cost, and window usage across all known models.

        Runs :meth:`estimate` for every model present in the current pricing
        table, including both family-level keys (``"sonnet"``) and full model
        names (``"claude-sonnet-4-6"``).

        Args:
            prompt: The prompt text to compare across models.

        Returns:
            Dict mapping each model/family name to its :class:`EstimationResult`.
            Models whose pricing cannot be resolved are silently skipped.
        """
        pricing = get_pricing()
        results: dict[str, EstimationResult] = {}
        for model_name in pricing:
            try:
                results[model_name] = self.estimate(prompt, model_name)
            except Exception as exc:
                logger.debug("Skipping model %r in compare_all_models: %s", model_name, exc)
        return results

    def truncate_to_token_limit(self, text: str, max_tokens: int) -> str:
        """Return *text* truncated at a token boundary to at most *max_tokens*."""
        tokens = self._enc.encode(text)
        if len(tokens) <= max_tokens:
            return text
        return self._enc.decode(tokens[:max_tokens])

    def fits_in_context(self, text: str, *, reserve_tokens: int = 0) -> bool:
        """Return True if *text* fits in context with *reserve_tokens* reserved."""
        limit = CONTEXT_WINDOWS.get(self.model)
        if limit is None:
            msg = f"Context limit not known for model {self.model!r}"
            raise ValueError(msg)
        # Strict: prompt + reserved must stay *below* the window (matches common guard semantics).
        return self.count_tokens(text) + reserve_tokens < limit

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
        model: str,
        pricing: dict[str, dict[str, float]],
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
        """Guess the context window for an unrecognised *model* name.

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
        print(f"ERROR: pricing fetch failed - {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    pricing_cli()
