"""MCP server exposing prompt-budget-guard tools via the Model Context Protocol."""

from __future__ import annotations

import os
from typing import Annotated, Any

from fastmcp import FastMCP
from pydantic import BaseModel, Field

from prompt_budget_guard.compressor import CompressionStrategy, ContextCompressor
from prompt_budget_guard.estimator import CONTEXT_LIMITS, TokenEstimator
from prompt_budget_guard.packer import PackingStrategy, TokenBudgetPacker
from prompt_budget_guard.tracker import UsageTracker

# ---------------------------------------------------------------------------
# Server initialisation
# ---------------------------------------------------------------------------

mcp = FastMCP(
    name="prompt-budget-guard",
    instructions=(
        "Tools for managing LLM prompt token budgets: count tokens, "
        "compress context, pack messages into a budget, and track usage costs."
    ),
)

# Shared instances (configured via environment variables)
_DEFAULT_MODEL = os.environ.get("PBG_MODEL", "gpt-4o")
_DEFAULT_DB = os.environ.get("PBG_DB", "usage.db")
_tracker: UsageTracker | None = None


def _get_tracker() -> UsageTracker:
    global _tracker
    if _tracker is None:
        _tracker = UsageTracker(_DEFAULT_DB)
    return _tracker


# ---------------------------------------------------------------------------
# Pydantic models for tool I/O
# ---------------------------------------------------------------------------


class EstimateRequest(BaseModel):
    text: str = Field(..., description="The text to count tokens for.")
    model: str = Field(default=_DEFAULT_MODEL, description="The LLM model name.")


class EstimateResponse(BaseModel):
    token_count: int
    model: str
    encoding: str
    character_count: int
    context_limit: int | None
    utilization_pct: float | None


class CompressRequest(BaseModel):
    text: str = Field(..., description="The text to compress.")
    target_tokens: int = Field(..., description="Maximum tokens in the output.")
    model: str = Field(default=_DEFAULT_MODEL)
    strategy: str = Field(
        default="ellipsis_middle",
        description=(
            "Compression strategy: truncate | ellipsis_middle | remove_whitespace "
            "| strip_comments | sentence_trim | summarize"
        ),
    )
    anthropic_api_key: str | None = Field(
        default=None,
        description="Anthropic API key (only required for 'summarize' strategy).",
    )


class CompressResponse(BaseModel):
    compressed_text: str
    original_tokens: int
    compressed_tokens: int
    tokens_saved: int
    savings_pct: float
    strategy: str


class PackRequest(BaseModel):
    texts: list[str] = Field(..., description="List of text snippets to pack.")
    budget: int = Field(..., description="Maximum total tokens.")
    model: str = Field(default=_DEFAULT_MODEL)
    strategy: str = Field(
        default="greedy",
        description="Packing strategy: greedy | priority | smallest_first | round_robin",
    )
    overhead_tokens: int = Field(
        default=0,
        description="Tokens already consumed (e.g. system prompt) to subtract from budget.",
    )


class PackResponse(BaseModel):
    included_indices: list[int]
    excluded_indices: list[int]
    total_tokens: int
    budget_tokens: int
    utilization_pct: float


class RecordUsageRequest(BaseModel):
    model: str = Field(..., description="The model that was called.")
    prompt_tokens: int
    completion_tokens: int
    tags: list[str] = Field(default_factory=list)


class RecordUsageResponse(BaseModel):
    record_id: str
    cost_usd: float
    total_tokens: int


class SummarizeUsageResponse(BaseModel):
    total_records: int
    total_tokens: int
    total_cost_usd: float
    models_used: list[str]
    average_tokens_per_call: float


# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------


@mcp.tool()
def estimate_tokens(
    text: Annotated[str, Field(description="The text to count tokens for.")],
    model: Annotated[str, Field(description="LLM model name.")] = _DEFAULT_MODEL,
) -> EstimateResponse:
    """Count the number of tokens in a piece of text for a given model."""
    estimator = TokenEstimator(model=model)
    result = estimator.estimate(text)
    return EstimateResponse(
        token_count=result.token_count,
        model=result.model,
        encoding=result.encoding_name,
        character_count=result.character_count,
        context_limit=result.context_limit,
        utilization_pct=result.utilization_pct,
    )


@mcp.tool()
def estimate_messages_tokens(
    messages: Annotated[
        list[dict[str, Any]],
        Field(description='List of {"role": ..., "content": ...} message dicts.'),
    ],
    model: Annotated[str, Field(description="LLM model name.")] = _DEFAULT_MODEL,
) -> EstimateResponse:
    """Count tokens for a chat message list (includes per-message overhead)."""
    estimator = TokenEstimator(model=model)
    result = estimator.estimate_messages(messages)
    return EstimateResponse(
        token_count=result.token_count,
        model=result.model,
        encoding=result.encoding_name,
        character_count=result.character_count,
        context_limit=result.context_limit,
        utilization_pct=result.utilization_pct,
    )


@mcp.tool()
def compress_text(
    text: Annotated[str, Field(description="Text to compress.")],
    target_tokens: Annotated[int, Field(description="Token budget for the output.")],
    model: Annotated[str, Field(description="LLM model name.")] = _DEFAULT_MODEL,
    strategy: Annotated[
        str,
        Field(
            description=(
                "Strategy: truncate | ellipsis_middle | remove_whitespace "
                "| strip_comments | sentence_trim | summarize"
            )
        ),
    ] = "ellipsis_middle",
    anthropic_api_key: Annotated[
        str | None, Field(description="Anthropic API key for summarize strategy.")
    ] = None,
) -> CompressResponse:
    """Compress text to fit within a token budget using the specified strategy."""
    try:
        strat = CompressionStrategy(strategy)
    except ValueError as exc:
        valid = [s.value for s in CompressionStrategy]
        raise ValueError(f"Invalid strategy {strategy!r}. Choose from: {valid}") from exc

    api_key = anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY")
    compressor = ContextCompressor(
        model=model,
        target_tokens=target_tokens,
        strategy=strat,
        anthropic_api_key=api_key,
    )
    result = compressor.compress(text)
    return CompressResponse(
        compressed_text=result.compressed_text,
        original_tokens=result.original_tokens,
        compressed_tokens=result.compressed_tokens,
        tokens_saved=result.tokens_saved,
        savings_pct=result.savings_pct,
        strategy=result.strategy,
    )


@mcp.tool()
def pack_texts(
    texts: Annotated[list[str], Field(description="Texts to pack into the budget.")],
    budget: Annotated[int, Field(description="Maximum total tokens.")],
    model: Annotated[str, Field(description="LLM model name.")] = _DEFAULT_MODEL,
    strategy: Annotated[
        str,
        Field(description="Strategy: greedy | priority | smallest_first | round_robin"),
    ] = "greedy",
    overhead_tokens: Annotated[
        int, Field(description="Pre-consumed tokens to deduct from budget.")
    ] = 0,
) -> PackResponse:
    """Select as many texts as possible to fit within a token budget."""
    try:
        strat = PackingStrategy(strategy)
    except ValueError as exc:
        valid = [s.value for s in PackingStrategy]
        raise ValueError(f"Invalid strategy {strategy!r}. Choose from: {valid}") from exc

    packer: TokenBudgetPacker[str] = TokenBudgetPacker(
        model=model,
        budget=budget,
        strategy=strat,
        overhead_tokens=overhead_tokens,
    )
    packed = packer.pack(texts)

    included_set = {id(t) for t in packed.included}
    included_indices = [i for i, t in enumerate(texts) if id(t) in included_set]
    excluded_indices = [i for i, t in enumerate(texts) if id(t) not in included_set]

    return PackResponse(
        included_indices=included_indices,
        excluded_indices=excluded_indices,
        total_tokens=packed.total_tokens,
        budget_tokens=packed.budget_tokens,
        utilization_pct=packed.utilization_pct,
    )


@mcp.tool()
def record_usage(
    model: Annotated[str, Field(description="The model that was called.")],
    prompt_tokens: Annotated[int, Field(description="Input token count.")],
    completion_tokens: Annotated[int, Field(description="Output token count.")],
    tags: Annotated[list[str], Field(description="Optional labels.")] = Field(
        default_factory=list
    ),
) -> RecordUsageResponse:
    """Record a token usage event and persist it to the local SQLite database."""
    from prompt_budget_guard.tracker import _compute_cost

    tracker = _get_tracker()
    record_id = tracker.record(
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        tags=tags,
    )
    cost = _compute_cost(model, prompt_tokens, completion_tokens)
    return RecordUsageResponse(
        record_id=record_id,
        cost_usd=cost,
        total_tokens=prompt_tokens + completion_tokens,
    )


@mcp.tool()
def get_usage_summary(
    model: Annotated[str | None, Field(description="Filter by model name.")] = None,
) -> SummarizeUsageResponse:
    """Return aggregate token usage and cost statistics from the local database."""
    tracker = _get_tracker()
    summary = tracker.summarize(model=model)
    return SummarizeUsageResponse(
        total_records=summary.total_records,
        total_tokens=summary.total_tokens,
        total_cost_usd=summary.total_cost_usd,
        models_used=summary.models_used,
        average_tokens_per_call=summary.average_tokens_per_call,
    )


@mcp.tool()
def list_context_limits() -> dict[str, int]:
    """Return the known context window sizes (in tokens) for supported models."""
    return dict(CONTEXT_LIMITS)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def serve(host: str = "0.0.0.0", port: int = 8000) -> None:
    """Start the MCP server (HTTP transport)."""
    mcp.run(transport="streamable-http", host=host, port=port)


if __name__ == "__main__":
    serve()
