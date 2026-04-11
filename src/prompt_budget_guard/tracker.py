"""Persistent LLM token-usage tracking backed by SQLite.

Every call to :meth:`UsageTracker.log` writes one row to a local SQLite
database.  :meth:`get_summary` aggregates those rows over a flexible time
period; :meth:`check_budget` compares current spending against per-project
limits configured with :meth:`set_budget`; and :meth:`get_burn_rate` computes
daily/weekly spending rates with a week-over-week trend.
"""

from __future__ import annotations

import logging
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

import sqlite_utils

from prompt_budget_guard.estimator import get_pricing

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Period parsing
# ---------------------------------------------------------------------------

_PERIOD_ALIASES: dict[str, int] = {
    "today": 1,
    "yesterday": 1,
    "7d": 7,
    "week": 7,
    "30d": 30,
    "month": 30,
    "90d": 90,
    "quarter": 90,
    "365d": 365,
    "year": 365,
    "all": 0,
}


def _parse_period(period: str) -> tuple[datetime | None, datetime | None]:
    """Convert a human-readable *period* string to ``(since, until)`` UTC datetimes.

    Supported formats:

    * Aliases: ``"today"``, ``"yesterday"``, ``"7d"``, ``"week"``, ``"30d"``,
      ``"month"``, ``"90d"``, ``"quarter"``, ``"365d"``, ``"year"``, ``"all"``
    * Rolling days: ``"14d"``, ``"60d"``, etc.
    * Calendar month: ``"2024-01"`` (full calendar month)
    * Calendar year: ``"2024"`` (full calendar year)

    Args:
        period: A period descriptor string.

    Returns:
        ``(since, until)`` where either may be ``None`` (unbounded end/start).

    Raises:
        ValueError: If *period* cannot be parsed.
    """
    now = datetime.now(tz=timezone.utc)

    if period in _PERIOD_ALIASES:
        days = _PERIOD_ALIASES[period]
        if days == 0:
            return None, None
        if period == "yesterday":
            start = (now - timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            return start, start.replace(hour=23, minute=59, second=59, microsecond=999999)
        return now - timedelta(days=days), now

    # "Nd" rolling window
    if re.match(r"^\d+d$", period):
        days = int(period[:-1])
        return now - timedelta(days=days), now

    # "YYYY-MM" calendar month
    if re.match(r"^\d{4}-\d{2}$", period):
        year, month = int(period[:4]), int(period[5:])
        start = datetime(year, month, 1, tzinfo=timezone.utc)
        end = (
            datetime(year + 1, 1, 1, tzinfo=timezone.utc)
            if month == 12
            else datetime(year, month + 1, 1, tzinfo=timezone.utc)
        )
        return start, end - timedelta(microseconds=1)

    # "YYYY" calendar year
    if re.match(r"^\d{4}$", period):
        year = int(period)
        start = datetime(year, 1, 1, tzinfo=timezone.utc)
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc) - timedelta(microseconds=1)
        return start, end

    raise ValueError(
        f"Unrecognised period {period!r}. "
        "Use 'today', '7d', '30d', 'all', 'YYYY-MM', 'YYYY', or 'Nd'."
    )


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class Summary:
    """Aggregate statistics over a filtered set of usage records."""

    period: str
    """The period descriptor that was queried (e.g. ``"7d"``, ``"2024-01"``)."""

    total_tokens_in: int
    """Sum of all input/prompt tokens in the period."""

    total_tokens_out: int
    """Sum of all output/completion tokens in the period."""

    total_cost_usd: float
    """Total estimated cost in USD for the period."""

    call_count: int
    """Number of individual API calls recorded."""

    models_used: list[str]
    """Distinct model identifiers seen in the period, sorted alphabetically."""

    projects: list[str]
    """Distinct project labels seen in the period, sorted alphabetically."""

    avg_cost_per_call: float
    """Mean cost per API call in USD (0.0 if *call_count* is 0)."""

    peak_day: str | None
    """ISO date (``YYYY-MM-DD``) of the day with the highest spend, or ``None``."""

    peak_day_cost: float
    """Total cost on :attr:`peak_day` in USD."""

    @property
    def total_tokens(self) -> int:
        """Combined input + output token count."""
        return self.total_tokens_in + self.total_tokens_out


@dataclass
class BudgetStatus:
    """Current budget consumption for a project over a given period."""

    remaining_tokens: int
    """Tokens remaining under the configured limit.

    :data:`sys.maxsize` indicates that no token budget has been set.
    """

    remaining_usd: float
    """USD remaining under the configured limit.

    ``-1.0`` indicates that no USD budget has been set.
    """

    pct_used: float
    """Percentage of the budget consumed (0–100).  0.0 when no budget is set."""

    over_budget: bool
    """``True`` if current spending exceeds either the token or USD limit."""


@dataclass
class BurnRate:
    """Rolling token-consumption and cost-rate metrics."""

    daily_usd: float
    """Average spend per calendar day over the past 7 days."""

    weekly_usd: float
    """Total spend over the past 7 days."""

    monthly_projected_usd: float
    """30-day cost projection based on :attr:`daily_usd`."""

    trend: str
    """Direction of spending change: ``"increasing"``, ``"decreasing"``, or
    ``"stable"``."""

    trend_pct: float
    """Week-over-week percentage change in spend (positive = more expensive)."""

    daily_tokens_in: float
    """Average input tokens per day over the last 7 days."""

    daily_tokens_out: float
    """Average output tokens per day over the last 7 days."""


# ---------------------------------------------------------------------------
# UsageTracker
# ---------------------------------------------------------------------------


class UsageTracker:
    """Log LLM API calls and query usage statistics from a SQLite database.

    Each call to :meth:`log` inserts one row.  :meth:`get_summary` aggregates
    over a flexible period; :meth:`check_budget` compares usage against limits
    set via :meth:`set_budget`; and :meth:`get_burn_rate` gives rolling-rate
    metrics.

    Example::

        tracker = UsageTracker("usage.db")
        row_id = tracker.log(
            tokens_in=1_200,
            tokens_out=350,
            model="claude-sonnet-4-6",
            cost=0.004725,
            project="my-app",
        )
        tracker.set_budget(max_tokens=500_000, max_usd=10.0, project="my-app")
        status = tracker.check_budget(project="my-app")
        print(status.over_budget, f"{status.pct_used:.1f}%")
    """

    _USAGE_TABLE: str = "usage"
    _BUDGETS_TABLE: str = "budgets"

    def __init__(
        self,
        db_path: str | Path = "usage.db",
        *,
        session_id: str | None = None,
    ) -> None:
        """
        Args:
            db_path: Path to the SQLite database file.  Pass ``":memory:"`` for
                an in-memory database (useful in tests).
            session_id: Optional label attached to every row inserted by this
                instance.  ``None`` stores a SQL NULL in the ``session_id``
                column.
        """
        self.db_path = db_path
        self.session_id = session_id
        self._db = sqlite_utils.Database(db_path)
        self._ensure_schema()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def log(
        self,
        tokens_in: int,
        tokens_out: int,
        model: str,
        cost: float,
        project: str,
        *,
        prompt_hash: str | None = None,
        metadata: dict | None = None,
    ) -> int:
        """Record a single LLM API call and return the new row's integer ID.

        Args:
            tokens_in: Number of input/prompt tokens consumed.
            tokens_out: Number of output/completion tokens generated.
            model: The model identifier (e.g. ``"claude-sonnet-4-6"``).
            cost: Total cost in USD for this call.
            project: A label grouping related calls (e.g. app or feature name).
            prompt_hash: Optional content hash of the prompt (e.g. SHA-256 hex
                digest).  Useful for deduplication or cache-hit analysis.
            metadata: Optional JSON-serialisable dict of extra fields stored
                alongside the record.

        Returns:
            Auto-assigned integer row ID of the newly created record.
        """
        import json

        now = datetime.now(tz=timezone.utc).isoformat()
        tbl = self._db[self._USAGE_TABLE]
        tbl.insert(  # type: ignore[union-attr]
            {
                "timestamp": now,
                "model": model,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "total_tokens": tokens_in + tokens_out,
                "cost_usd": cost,
                "project": project,
                "session_id": self.session_id,
                "prompt_hash": prompt_hash,
                "metadata": json.dumps(metadata or {}),
            }
        )
        return int(tbl.last_pk)  # type: ignore[union-attr, arg-type]

    def log_from_response(
        self,
        response: object,
        *,
        model: str | None = None,
        project: str = "default",
    ) -> int:
        """Record usage directly from an Anthropic or OpenAI SDK response object.

        Supports ``anthropic.types.Message`` (``usage.input_tokens``) and
        OpenAI ``ChatCompletion`` (``usage.prompt_tokens``).  Cost is computed
        automatically from the current pricing table.

        Args:
            response: The raw SDK response object.
            model: Override the model name extracted from the response.
            project: Project label for the record.

        Returns:
            Auto-assigned integer row ID of the created record.

        Raises:
            ValueError: If the response has no recognisable ``.usage`` attribute
                or the usage object does not contain expected token fields.
        """
        usage = getattr(response, "usage", None)
        if usage is None:
            raise ValueError("Response object has no .usage attribute")

        detected_model: str = model or getattr(response, "model", "unknown")

        if hasattr(usage, "input_tokens"):
            tokens_in, tokens_out = int(usage.input_tokens), int(usage.output_tokens)
        elif hasattr(usage, "prompt_tokens"):
            tokens_in = int(usage.prompt_tokens)
            tokens_out = int(usage.completion_tokens)
        else:
            raise ValueError(f"Unrecognised usage object type: {type(usage)}")

        cost = self._compute_cost(detected_model, tokens_in, tokens_out)
        return self.log(
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            model=detected_model,
            cost=cost,
            project=project,
        )

    def get_summary(
        self,
        period: str = "30d",
        project: str | None = None,
    ) -> Summary:
        """Return aggregate usage statistics for the specified time period.

        Args:
            period: Time window to aggregate.  Supported values:

                * Aliases: ``"today"``, ``"7d"``, ``"week"``, ``"30d"``,
                  ``"month"``, ``"90d"``, ``"quarter"``, ``"year"``, ``"all"``
                * Rolling: ``"14d"``, ``"60d"``, …
                * Calendar month: ``"2024-01"``
                * Calendar year: ``"2024"``
            project: Filter results to this project label.  ``None`` (default)
                aggregates across all projects.

        Returns:
            :class:`Summary` with aggregated metrics for the period.
        """
        since, until = _parse_period(period)
        rows = list(self._query_rows(since=since, until=until, project=project))

        if not rows:
            return Summary(
                period=period,
                total_tokens_in=0,
                total_tokens_out=0,
                total_cost_usd=0.0,
                call_count=0,
                models_used=[],
                projects=[],
                avg_cost_per_call=0.0,
                peak_day=None,
                peak_day_cost=0.0,
            )

        total_in = sum(r["tokens_in"] for r in rows)
        total_out = sum(r["tokens_out"] for r in rows)
        total_cost = sum(r["cost_usd"] for r in rows)
        models = sorted({r["model"] for r in rows})
        projects = sorted({r["project"] for r in rows})

        day_costs: dict[str, float] = {}
        for r in rows:
            day = r["timestamp"][:10]
            day_costs[day] = day_costs.get(day, 0.0) + r["cost_usd"]
        peak_day = max(day_costs, key=day_costs.__getitem__)

        return Summary(
            period=period,
            total_tokens_in=total_in,
            total_tokens_out=total_out,
            total_cost_usd=round(total_cost, 8),
            call_count=len(rows),
            models_used=models,
            projects=projects,
            avg_cost_per_call=round(total_cost / len(rows), 8),
            peak_day=peak_day,
            peak_day_cost=round(day_costs[peak_day], 8),
        )

    def set_budget(
        self,
        *,
        max_tokens: int = 0,
        max_usd: float = 0.0,
        project: str = "default",
    ) -> None:
        """Configure or update a budget limit for a project.

        Budget limits are applied per rolling 30-day period in
        :meth:`check_budget`.  Call this method again with new values to update
        an existing limit.

        Args:
            max_tokens: Maximum combined input+output tokens per rolling 30-day
                period.  Pass ``0`` to impose no token limit.
            max_usd: Maximum spend in USD per rolling 30-day period.  Pass
                ``0.0`` to impose no USD limit.
            project: Project label this budget applies to.  Defaults to
                ``"default"``.
        """
        self._db[self._BUDGETS_TABLE].upsert(  # type: ignore[union-attr]
            {"project": project, "max_tokens": max_tokens, "max_usd": max_usd},
            pk="project",
        )

    def check_budget(
        self,
        project: str | None = None,
        period: str | None = None,
    ) -> BudgetStatus:
        """Compare current spending against the configured budget for *project*.

        If no budget has been configured for *project*, all remaining values
        reflect an unbounded allowance (``over_budget=False``,
        ``pct_used=0.0``, ``remaining_tokens=sys.maxsize``,
        ``remaining_usd=-1.0``).

        Args:
            project: Project label to check.  Falls back to ``"default"`` when
                ``None``.
            period: Time window over which to measure spend.  Defaults to
                ``"30d"`` (rolling 30 days) when ``None``.

        Returns:
            :class:`BudgetStatus` with remaining capacity and an over-budget
            flag.
        """
        effective_project = project or "default"
        effective_period = period or "30d"

        budget_row: dict | None = next(
            self._db[self._BUDGETS_TABLE].rows_where(  # type: ignore[union-attr]
                "project = ?", [effective_project]
            ),
            None,
        )

        summary = self.get_summary(effective_period, project=effective_project)

        if budget_row is None:
            return BudgetStatus(
                remaining_tokens=sys.maxsize,
                remaining_usd=-1.0,
                pct_used=0.0,
                over_budget=False,
            )

        max_tokens: int = int(budget_row["max_tokens"])
        max_usd: float = float(budget_row["max_usd"])
        used_tokens: int = summary.total_tokens
        used_usd: float = summary.total_cost_usd

        has_token_limit = max_tokens > 0
        has_usd_limit = max_usd > 0.0

        if not has_token_limit and not has_usd_limit:
            # Budget row exists but all limits are zero → treat as unlimited
            return BudgetStatus(
                remaining_tokens=sys.maxsize,
                remaining_usd=-1.0,
                pct_used=0.0,
                over_budget=False,
            )

        pct_tokens = (used_tokens / max_tokens * 100) if has_token_limit else 0.0
        pct_usd = (used_usd / max_usd * 100) if has_usd_limit else 0.0
        pct_used = round(max(pct_tokens, pct_usd), 4)

        over_budget = (has_token_limit and used_tokens > max_tokens) or (
            has_usd_limit and used_usd > max_usd
        )

        remaining_tokens = (
            max(0, max_tokens - used_tokens) if has_token_limit else sys.maxsize
        )
        remaining_usd = (
            round(max(0.0, max_usd - used_usd), 8) if has_usd_limit else -1.0
        )

        return BudgetStatus(
            remaining_tokens=remaining_tokens,
            remaining_usd=remaining_usd,
            pct_used=pct_used,
            over_budget=over_budget,
        )

    def get_burn_rate(self) -> BurnRate:
        """Compute rolling spend and token-consumption rates.

        Calculates metrics over the past 7 and 14 days to determine the current
        daily rate, a 30-day cost projection, and the week-over-week trend.

        Returns:
            :class:`BurnRate` with daily/weekly/projected USD costs and a trend
            indicator (``"increasing"``, ``"decreasing"``, or ``"stable"``).
        """
        now = datetime.now(tz=timezone.utc)
        week_since = now - timedelta(days=7)
        fortnight_since = now - timedelta(days=14)

        this_week = list(self._query_rows(since=week_since, until=now))
        prev_week = list(self._query_rows(since=fortnight_since, until=week_since))

        weekly_cost = sum(r["cost_usd"] for r in this_week)
        prev_weekly_cost = sum(r["cost_usd"] for r in prev_week)
        daily_usd = weekly_cost / 7

        tokens_in_total = sum(r["tokens_in"] for r in this_week)
        tokens_out_total = sum(r["tokens_out"] for r in this_week)

        if prev_weekly_cost == 0:
            trend_pct = 0.0
            trend = "stable"
        else:
            trend_pct = round(
                (weekly_cost - prev_weekly_cost) / prev_weekly_cost * 100, 2
            )
            if trend_pct > 5:
                trend = "increasing"
            elif trend_pct < -5:
                trend = "decreasing"
            else:
                trend = "stable"

        return BurnRate(
            daily_usd=round(daily_usd, 8),
            weekly_usd=round(weekly_cost, 8),
            monthly_projected_usd=round(daily_usd * 30, 6),
            trend=trend,
            trend_pct=trend_pct,
            daily_tokens_in=round(tokens_in_total / 7, 1),
            daily_tokens_out=round(tokens_out_total / 7, 1),
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _ensure_schema(self) -> None:
        """Create the usage and budgets tables and indices if they do not exist."""
        if self._USAGE_TABLE not in self._db.table_names():
            self._db[self._USAGE_TABLE].create(  # type: ignore[union-attr]
                {
                    "id": int,
                    "timestamp": str,
                    "model": str,
                    "tokens_in": int,
                    "tokens_out": int,
                    "total_tokens": int,
                    "cost_usd": float,
                    "project": str,
                    "session_id": str,
                    "prompt_hash": str,
                    "metadata": str,
                },
                pk="id",
            )
            for col in ("model", "project", "session_id", "timestamp", "prompt_hash"):
                self._db[self._USAGE_TABLE].create_index(  # type: ignore[union-attr]
                    [col], if_not_exists=True
                )

        if self._BUDGETS_TABLE not in self._db.table_names():
            self._db[self._BUDGETS_TABLE].create(  # type: ignore[union-attr]
                {
                    "project": str,
                    "max_tokens": int,
                    "max_usd": float,
                },
                pk="project",
            )

    def _query_rows(
        self,
        *,
        since: datetime | None,
        until: datetime | None,
        model: str | None = None,
        project: str | None = None,
    ) -> Iterable[dict]:
        """Yield raw rows matching the given filters.

        Args:
            since: Inclusive lower bound on ``timestamp`` (UTC).
            until: Inclusive upper bound on ``timestamp`` (UTC).
            model: Exact model name filter, or ``None`` for all models.
            project: Exact project label filter, or ``None`` for all projects.

        Yields:
            Row dicts from the usage table.
        """
        clauses: list[str] = []
        params: list[object] = []

        if since:
            clauses.append("timestamp >= ?")
            params.append(since.isoformat())
        if until:
            clauses.append("timestamp <= ?")
            params.append(until.isoformat())
        if model:
            clauses.append("model = ?")
            params.append(model)
        if project:
            clauses.append("project = ?")
            params.append(project)

        where = " AND ".join(clauses) if clauses else None
        yield from (
            self._db[self._USAGE_TABLE].rows_where(where, params)  # type: ignore[union-attr]
            if where
            else self._db[self._USAGE_TABLE].rows  # type: ignore[union-attr]
        )

    @staticmethod
    def _compute_cost(model: str, tokens_in: int, tokens_out: int) -> float:
        """Estimate the USD cost for *model* given token counts.

        Args:
            model: Model identifier.
            tokens_in: Input token count.
            tokens_out: Output token count.

        Returns:
            Estimated cost in USD, or 0.0 if the model is not in the pricing
            table.
        """
        pricing = get_pricing()
        costs: dict[str, float] | None = pricing.get(model)
        if costs is None:
            lower = model.lower()
            for family in ("haiku", "sonnet", "opus"):
                if family in lower and family in pricing:
                    costs = pricing[family]
                    break
        if costs is None:
            return 0.0
        return (tokens_in / 1_000_000) * costs["in"] + (
            tokens_out / 1_000_000
        ) * costs["out"]
