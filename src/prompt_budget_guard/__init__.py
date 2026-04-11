"""prompt-budget-guard: Token estimation, context packing, and budget tracking for LLM applications."""

from __future__ import annotations

__version__ = "0.1.0"
__all__ = [
    # estimator
    "TokenEstimator",
    "EstimateResult",
    "PRICING",
    "CONTEXT_WINDOWS",
    "get_pricing",
    "refresh_pricing",
    # packer
    "ContextPacker",
    "PackResult",
    # tracker
    "UsageTracker",
    "UsageRecord",
    "UsageSummary",
    "BudgetExceededError",
    "BudgetStatus",
    "BurnRate",
    # backward-compat alias
    "Summary",
    # compressor
    "PromptCompressor",
    "CompressResult",
    "CacheHint",
    "Strategy",
]

from prompt_budget_guard.compressor import (
    CacheHint,
    CompressResult,
    PromptCompressor,
    Strategy,
)
from prompt_budget_guard.estimator import (
    CONTEXT_WINDOWS,
    PRICING,
    EstimateResult,
    TokenEstimator,
    get_pricing,
    refresh_pricing,
)
from prompt_budget_guard.packer import ContextPacker, PackResult
from prompt_budget_guard.tracker import (
    BudgetExceededError,
    BudgetStatus,
    BurnRate,
    Summary,
    UsageRecord,
    UsageSummary,
    UsageTracker,
)
