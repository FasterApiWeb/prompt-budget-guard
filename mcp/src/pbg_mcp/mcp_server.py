"""FastMCP server: nine tools for tokens, packing, compression, spend, budgets, and sessions."""

from __future__ import annotations

import contextlib
import json
import os
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from fastmcp import FastMCP
from pydantic import Field

from prompt_budget_guard.compressor import PromptCompressor, Strategy
from prompt_budget_guard.estimator import TokenEstimator, get_pricing
from prompt_budget_guard.log_reader import ClaudeLogReader
from prompt_budget_guard.packer import ContextPacker
from prompt_budget_guard.tracker import Surface, UsageRecord, UsageTracker

# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------

mcp = FastMCP(
    name="prompt-budget-guard",
    instructions=(
        "Prompt Budget Guard: estimate tokens and cost, pack files into a budget, "
        "compress prompts, summarize spend, check budgets, log usage, suggest models, "
        "surface cache hints, and read live session stats from Claude Code JSONL logs. "
        "Call read_session_tool to inspect your own token burn mid-session and "
        "self-regulate context length. Each tool call is logged to SQLite with surface=mcp."
    ),
)

_DEFAULT_DB = os.environ.get("PBG_DB", "usage.db")
_DEFAULT_MODEL = os.environ.get("PBG_MODEL", "sonnet")

_MODEL_ALIASES: dict[str, str] = {
    "haiku": "haiku",
    "sonnet": "sonnet",
    "opus": "opus",
}
_MODEL_IDS: dict[str, str] = {
    "haiku": "claude-haiku-4-5",
    "sonnet": "claude-sonnet-4-6",
    "opus": "claude-opus-4-6",
}

_tracker: UsageTracker | None = None


def _get_tracker() -> UsageTracker:
    global _tracker
    if _tracker is None:
        _tracker = UsageTracker(_DEFAULT_DB)
    return _tracker


def _resolve_family(model: str | None) -> str:
    if not model:
        return _DEFAULT_MODEL
    key = model.strip().lower()
    if key in _MODEL_ALIASES:
        return _MODEL_ALIASES[key]
    if key in _MODEL_IDS:
        return key
    return "sonnet"


def _full_model_id(family: str) -> str:
    return _MODEL_IDS.get(family, family)


def _warning_public(level: str) -> str:
    return "warning" if level == "warn" else level


def _estimate_one(prompt: str, family: str) -> dict[str, Any]:
    mid = _full_model_id(family)
    est = TokenEstimator(model=mid)
    r = est.estimate(prompt, mid)
    return {
        "tokens": r.token_count,
        "cost_usd": r.cost_usd,
        "window_pct": r.window_pct,
        "warning_level": _warning_public(r.warning_level),
        "model": r.model,
    }


def _log_mcp(
    *,
    tool: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    project: str = "default",
    metadata: dict[str, Any] | None = None,
) -> str:
    meta: dict[str, Any] = {"mcp_tool": tool, **(metadata or {})}
    rid: str = _get_tracker().record(
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        project=project,
        surface="mcp",
        metadata=meta,
    )
    return rid


def _since_for_period(period: str) -> datetime | None:
    now = datetime.now(tz=UTC)
    if period == "daily":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "weekly":
        return now - timedelta(days=7)
    if period == "monthly":
        return now - timedelta(days=30)
    if period == "all":
        return None
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _aggregate_spend_rows(
    rows: list[UsageRecord],
    *,
    project: str | None,
    surface: str | None,
) -> dict[str, Any]:
    by_model: dict[str, dict[str, float]] = defaultdict(lambda: {"tokens": 0.0, "cost_usd": 0.0})
    by_surface: dict[str, dict[str, float]] = defaultdict(lambda: {"tokens": 0.0, "cost_usd": 0.0})
    by_project: dict[str, dict[str, float]] = defaultdict(lambda: {"tokens": 0.0, "cost_usd": 0.0})
    total_tokens = 0
    total_cost = 0.0
    for r in rows:
        if project is not None and r.project != project:
            continue
        if surface is not None and r.surface != surface:
            continue
        tok = int(r.prompt_tokens) + int(r.completion_tokens)
        cost = float(r.cost_usd)
        total_tokens += tok
        total_cost += cost
        by_model[r.model]["tokens"] += tok
        by_model[r.model]["cost_usd"] += cost
        by_surface[str(r.surface)]["tokens"] += tok
        by_surface[str(r.surface)]["cost_usd"] += cost
        by_project[r.project]["tokens"] += tok
        by_project[r.project]["cost_usd"] += cost

    def norm(d: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        for k, v in d.items():
            out[k] = {"tokens": int(v["tokens"]), "cost_usd": round(v["cost_usd"], 8)}
        return out

    return {
        "total_tokens": total_tokens,
        "total_cost_usd": round(total_cost, 8),
        "by_model": norm(dict(by_model)),
        "by_surface": norm(dict(by_surface)),
        "by_project": norm(dict(by_project)),
    }


# ---------------------------------------------------------------------------
# Tools (exactly 8)
# ---------------------------------------------------------------------------


@mcp.tool()
def estimate_tokens_tool(
    prompt: Annotated[str, Field(description="Prompt or text to estimate.")],
    model: Annotated[
        str | None,
        Field(description="Optional: haiku | sonnet | opus (default from PBG_MODEL or sonnet)."),
    ] = None,
) -> dict[str, Any]:
    """Estimate tokens, cost, and window usage; include Haiku/Sonnet/Opus comparison."""
    fam = _resolve_family(model)
    primary = _estimate_one(prompt, fam)
    compare = {k: _estimate_one(prompt, k) for k in ("haiku", "sonnet", "opus")}
    ptok = len(prompt) // 4 + 1
    _log_mcp(
        tool="estimate_tokens_tool",
        model=primary["model"],
        prompt_tokens=max(1, ptok),
        completion_tokens=0,
        metadata={"primary_family": fam},
    )
    return {
        "tokens": primary["tokens"],
        "cost_usd": primary["cost_usd"],
        "window_pct": primary["window_pct"],
        "warning_level": primary["warning_level"],
        "compare": compare,
    }


@mcp.tool()
def pack_context_tool(
    file_paths: Annotated[list[str], Field(description="Absolute or relative file paths.")],
    budget_tokens: Annotated[int, Field(description="Maximum total tokens to pack.", ge=1)],
    query: Annotated[str, Field(description="Natural-language relevance query.")],
    pinned_files: Annotated[
        list[str] | None,
        Field(description="Paths always included first."),
    ] = None,
) -> dict[str, Any]:
    """Pack source files into a token budget using BM25-style relevance."""
    paths = [Path(p) for p in file_paths]
    pins = [Path(p) for p in (pinned_files or []) if p]
    packer = ContextPacker(model=_full_model_id("sonnet"))
    result = packer.pack(paths, budget_tokens=budget_tokens, query=query, pinned=pins or None)
    text_sample = " ".join(str(p) for p in result.included)[:4000]
    ptok = max(1, len(text_sample) // 8)
    _log_mcp(
        tool="pack_context_tool",
        model=_full_model_id("sonnet"),
        prompt_tokens=ptok,
        completion_tokens=0,
        metadata={"included_n": len(result.included), "dropped_n": len(result.dropped)},
    )
    return {
        "included": [str(p) for p in result.included],
        "dropped": [str(p) for p in result.dropped],
        "total_tokens": result.total_tokens,
        "savings_pct": result.savings_pct,
    }


@mcp.tool()
def compress_prompt_tool(
    prompt: Annotated[str, Field(description="Prompt text to compress.")],
) -> dict[str, Any]:
    """Compress prompt toward a smaller token footprint; include cache hints for original."""
    est = TokenEstimator(model=_full_model_id("sonnet"))
    n = est.count_tokens(prompt)
    target = max(256, n // 2)
    pc = PromptCompressor(
        target_tokens=target,
        model=_full_model_id("sonnet"),
        strategy=Strategy.ELLIPSIS_MIDDLE,
    )
    res = pc.compress(prompt)
    hints = pc.get_cache_hints(prompt)
    cache_hints = [
        {
            "text": h.text if len(h.text) <= 10_000 else h.text[:10_000] + "…",
            "tokens": h.tokens,
            "type": "static_block",
        }
        for h in hints
    ]
    _log_mcp(
        tool="compress_prompt_tool",
        model=_full_model_id("sonnet"),
        prompt_tokens=res.original_tokens,
        completion_tokens=res.compressed_tokens,
        metadata={"strategy": res.strategy},
    )
    return {
        "original_tokens": res.original_tokens,
        "compressed_tokens": res.compressed_tokens,
        "savings_pct": res.savings_pct,
        "compressed_text": res.text,
        "cache_hints": cache_hints,
    }


@mcp.tool()
def get_spend_summary_tool(
    period: Annotated[
        Literal["daily", "weekly", "monthly", "all"],
        Field(description="Time window for usage aggregation."),
    ],
    project: Annotated[str | None, Field(description="Filter by project label.")] = None,
    surface: Annotated[
        str | None,
        Field(description="Optional: cli | vscode | mcp"),
    ] = None,
) -> dict[str, Any]:
    """Aggregate spend and token totals with per-model / surface / project breakdowns."""
    tr = _get_tracker()
    since = _since_for_period(period)
    rows_all = tr.get_records(since=since, limit=100_000, project=project, surface=surface)
    out = _aggregate_spend_rows(rows_all, project=project, surface=None)
    ptok = min(8000, sum(len(str(r)) for r in rows_all) // 4 + 1)
    _log_mcp(
        tool="get_spend_summary_tool",
        model=_full_model_id("sonnet"),
        prompt_tokens=max(1, ptok),
        completion_tokens=0,
        project=project or "default",
        metadata={"period": period, "surface_filter": surface},
    )
    return out


@mcp.tool()
def check_budget_tool(
    project: Annotated[str | None, Field(description="Project key (default: default).")] = None,
    period: Annotated[
        Literal["daily", "weekly", "monthly"],
        Field(description="Budget period row to read."),
    ] = "daily",
) -> dict[str, Any]:
    """Compare usage in the window against the configured token (and optional USD) cap."""
    tr = _get_tracker()
    proj = project or "default"
    row = tr._conn.execute(
        "SELECT limit_tokens, limit_usd FROM budgets WHERE period = ? AND project = ?",
        (period, proj),
    ).fetchone()
    limit_tok = int(row["limit_tokens"]) if row else 0
    limit_usd = float(row["limit_usd"]) if row and row["limit_usd"] is not None else 0.0

    since = _since_for_period(period)
    summ = tr.summarize(project=proj, since=since)
    used_tok = summ.total_tokens
    used_usd = float(summ.total_cost_usd)

    remaining_tokens = max(0, limit_tok - used_tok) if limit_tok > 0 else 0
    remaining_usd = max(0.0, limit_usd - used_usd) if limit_usd > 0 else 0.0
    pct_used = (used_tok / limit_tok * 100.0) if limit_tok > 0 else 0.0
    over_budget = (limit_tok > 0 and used_tok > limit_tok) or (
        limit_usd > 0 and used_usd > limit_usd
    )

    _log_mcp(
        tool="check_budget_tool",
        model=_full_model_id("sonnet"),
        prompt_tokens=64,
        completion_tokens=0,
        project=proj,
        metadata={"period": period, "pct_used": round(pct_used, 4)},
    )
    return {
        "remaining_tokens": remaining_tokens,
        "remaining_usd": round(remaining_usd, 8),
        "pct_used": round(pct_used, 4),
        "over_budget": over_budget,
    }


@mcp.tool()
def log_usage_tool(
    tokens_in: Annotated[int, Field(description="Prompt / input tokens.", ge=0)],
    tokens_out: Annotated[int, Field(description="Completion / output tokens.", ge=0)],
    model: Annotated[str, Field(description="Model identifier used for the call.")],
    cost_usd: Annotated[float, Field(description="Total USD cost for the call.")],
    project: Annotated[str | None, Field(description="Project label.")] = None,
    surface: Annotated[
        str | None,
        Field(description="Originating surface (default mcp)."),
    ] = None,
) -> dict[str, Any]:
    """Persist a usage row (defaults surface=mcp)."""
    surf: Surface = cast(Surface, surface or "mcp")
    rid = _get_tracker().record(
        model=model,
        prompt_tokens=tokens_in,
        completion_tokens=tokens_out,
        project=project or "default",
        surface=surf,
        cost_usd=cost_usd,
        metadata={"source": "log_usage_tool"},
    )
    return {"success": True, "id": rid}


@mcp.tool()
def suggest_model_tool(
    task_description: Annotated[str, Field(description="Short description of the task.")],
    max_cost_usd: Annotated[
        float | None,
        Field(description="Optional rough upper bound on cost per 1M input tokens."),
    ] = None,
) -> dict[str, Any]:
    """Recommend a Claude tier from the task text and optional cost ceiling."""
    text = task_description.lower()
    pricing = get_pricing()
    families: list[tuple[str, str, float]] = []
    for fam, mid in _MODEL_IDS.items():
        costs = pricing.get(mid) or pricing.get(fam)
        if not costs:
            continue
        inp = float(costs["in"])
        families.append((fam, mid, inp))
    families.sort(key=lambda x: x[2])

    if max_cost_usd is not None:
        affordable = [f for f in families if f[2] <= max_cost_usd]
        chosen = affordable[0] if affordable else families[0]
    else:
        if any(k in text for k in ("reason", "complex", "math", "proof", "architecture")):
            chosen = next(x for x in families if x[0] == "opus")
        elif any(k in text for k in ("simple", "classify", "extract", "cheap", "haiku")):
            chosen = next(x for x in families if x[0] == "haiku")
        else:
            chosen = next(x for x in families if x[0] == "sonnet")

    fam, mid, _in_rate = chosen
    est = TokenEstimator(model=mid)
    sample = task_description[:2000]
    r = est.estimate(sample, mid)
    alts = [{"model": x[1], "input_per_1m_usd": x[2]} for x in families if x[0] != fam]

    _log_mcp(
        tool="suggest_model_tool",
        model=mid,
        prompt_tokens=max(1, len(task_description) // 4),
        completion_tokens=0,
        metadata={"recommended_family": fam},
    )
    return {
        "recommended": mid,
        "reason": f"Selected {fam} based on task heuristics and pricing.",
        "cost_estimate": {
            "model": mid,
            "sample_tokens": r.token_count,
            "sample_cost_usd": r.cost_usd,
        },
        "alternatives": alts,
    }


@mcp.tool()
def get_cache_hints_tool(
    prompt: Annotated[str, Field(description="Full prompt to analyse for cache breakpoints.")],
) -> dict[str, Any]:
    """Return cacheable sections and estimated savings if breakpoints are applied."""
    pc = PromptCompressor(
        target_tokens=max(512, len(prompt) // 8),
        model=_full_model_id("sonnet"),
        strategy=Strategy.ELLIPSIS_MIDDLE,
    )
    hints = pc.get_cache_hints(prompt)
    est = TokenEstimator(model=_full_model_id("sonnet"))
    total = est.count_tokens(prompt)
    cached = sum(h.tokens for h in hints)
    potential = round((cached / total) * 100.0, 2) if total > 0 else 0.0
    sections = [
        {
            "text": h.text,
            "tokens": h.tokens,
            "type": "static_block",
        }
        for h in hints
    ]
    _log_mcp(
        tool="get_cache_hints_tool",
        model=_full_model_id("sonnet"),
        prompt_tokens=total,
        completion_tokens=len(hints),
        metadata={"sections": len(hints)},
    )
    return {
        "cacheable_sections": sections,
        "potential_savings_pct": potential,
    }


# ---------------------------------------------------------------------------
# Session log helpers (used by read_session_tool)
# ---------------------------------------------------------------------------


def _read_jsonl_meta(path: Path) -> tuple[datetime | None, datetime | None, int]:
    """Single-pass scan of a JSONL session file.

    Returns ``(first_ts, last_ts, turn_count)`` where *turn_count* is the
    number of ``type=user`` lines (i.e. human turns).
    """
    times: list[datetime] = []
    turns = 0
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    obj: dict[str, Any] = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if obj.get("type") == "user":
                    turns += 1
                msg = obj.get("message")
                ts_raw = (msg.get("timestamp") if isinstance(msg, dict) else None) or obj.get(
                    "timestamp"
                )
                if ts_raw is None:
                    continue
                s = str(ts_raw).strip()
                if not s:
                    continue
                try:
                    times.append(datetime.fromisoformat(s.replace("Z", "+00:00")))
                except ValueError:
                    with contextlib.suppress(ValueError, OSError):
                        times.append(datetime.fromtimestamp(float(ts_raw), tz=UTC))
    except OSError:
        pass
    if not times:
        return None, None, turns
    return min(times), max(times), turns


def _compute_cache_savings_usd(model: str, cache_hits: int) -> float:
    """USD saved by serving *cache_hits* tokens from cache vs. full input price.

    Cache reads are billed at 10 % of the normal input rate, so the saving
    per token is 90 % of the input rate.
    """
    if cache_hits <= 0:
        return 0.0
    pricing = get_pricing()
    costs = pricing.get(model)
    if costs is None:
        lower = model.lower()
        for fam in ("haiku", "sonnet", "opus"):
            if fam in lower:
                costs = pricing.get(fam)
                break
    if costs is None:
        return 0.0
    inp_per_m = float(costs["in"])
    return round(cache_hits * inp_per_m * 0.90 / 1_000_000, 8)


# ---------------------------------------------------------------------------
# Tool 9: read_session_tool
# ---------------------------------------------------------------------------


@mcp.tool()
def read_session_tool(
    session_id: Annotated[
        str | None,
        Field(description="Specific session UUID (stem of the .jsonl filename)."),
    ] = None,
    project: Annotated[
        str | None,
        Field(
            description=(
                "Filter sessions by project name "
                "(substring match against the directory in the JSONL path)."
            )
        ),
    ] = None,
    latest: Annotated[
        bool,
        Field(
            description=(
                "Return the most recently modified session. "
                "This is the default when no session_id is supplied."
            )
        ),
    ] = False,
) -> dict[str, Any]:
    """Read live token usage, cost, and burn-rate stats from Claude Code JSONL logs.

    Designed for Claude Code to introspect its **own** token consumption
    mid-session and self-regulate context length before hitting expensive
    context limits.  ``estimated_session_end_cost`` projects current spend
    forward by one more hour at the observed burn rate.
    """
    _ = latest  # selecting the newest session is the default when session_id is absent
    reader = ClaudeLogReader()
    sessions = reader.find_sessions()  # already sorted newest-first

    if not sessions:
        return {
            "error": (
                "No Claude Code session logs found under "
                "~/.claude/projects or ~/.config/claude/projects."
            )
        }

    # Optional project filter (substring match on path + project_name)
    if project:
        proj_lower = project.lower()
        sessions = [
            s
            for s in sessions
            if proj_lower in s.project_name.lower() or proj_lower in str(s.path).lower()
        ]
        if not sessions:
            return {"error": f"No sessions found matching project: {project!r}"}

    # Session selection
    if session_id:
        matches = [s for s in sessions if s.session_id == session_id]
        if not matches:
            preview = [s.session_id for s in sessions[:5]]
            return {
                "error": f"Session {session_id!r} not found.",
                "available_sessions": preview,
            }
        meta = matches[0]
    else:
        meta = sessions[0]  # newest

    # Parse full stats via ClaudeLogReader
    stats = reader.parse_session(meta.path)

    # Extract timestamps and turn count in a single pass
    first_ts, last_ts, turn_count = _read_jsonl_meta(meta.path)

    # Fallback to file mtime when JSONL contains no embedded timestamps
    mtime_dt = datetime.fromtimestamp(meta.last_modified, tz=UTC)
    if last_ts is None:
        last_ts = mtime_dt
    if first_ts is None:
        first_ts = (
            last_ts - timedelta(minutes=stats.duration_minutes)
            if stats.duration_minutes > 0
            else last_ts
        )

    # Dominant model (most tokens in + out)
    model = "claude-sonnet-4-6"
    if stats.model_breakdown:
        model = max(
            stats.model_breakdown.items(),
            key=lambda x: x[1]["tokens_in"] + x[1]["tokens_out"],
        )[0]

    cache_savings_usd = _compute_cache_savings_usd(model, stats.cache_hits)

    duration_hours = stats.duration_minutes / 60.0
    burn_rate_per_hour = round(stats.cost_usd / duration_hours, 8) if duration_hours > 0 else 0.0
    # Project: current spend + one more hour at the current burn rate
    estimated_session_end_cost = round(stats.cost_usd + burn_rate_per_hour, 8)

    return {
        "session_id": meta.session_id,
        "project": meta.project_name,
        "started_at": first_ts.isoformat(),
        "last_activity": last_ts.isoformat(),
        "total_tokens_in": stats.total_in,
        "total_tokens_out": stats.total_out,
        "cache_hits": stats.cache_hits,
        "cache_savings_usd": cache_savings_usd,
        "cost_usd": stats.cost_usd,
        "model": model,
        "turn_count": turn_count,
        "burn_rate_per_hour": burn_rate_per_hour,
        "estimated_session_end_cost": estimated_session_end_cost,
    }


def serve(host: str = "0.0.0.0", port: int = 8000) -> None:
    """Start the MCP server (HTTP transport)."""
    mcp.run(transport="streamable-http", host=host, port=port)


if __name__ == "__main__":
    serve()
