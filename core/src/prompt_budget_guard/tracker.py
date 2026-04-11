"""Persistent LLM token-usage tracking backed by SQLite.

The database schema is created (or migrated) automatically the first time a
:class:`UsageTracker` instance is constructed—no manual setup required.

Quick start::

    tracker = UsageTracker("usage.db")
    record_id = tracker.record(
        model="claude-sonnet-4-6",
        prompt_tokens=1_200,
        completion_tokens=350,
        project="my-app",
        surface="cli",
    )
    summary = tracker.summarize()
    print(f"{summary.total_records} calls, {summary.total_tokens} tokens")

    with tracker.budget_guard(max_tokens=500_000) as summary:
        # UsageBudgetExceededError raised on exit if limit is breached
        tracker.record(model="gpt-4o", prompt_tokens=100, completion_tokens=50)
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from prompt_budget_guard.core.migration import migrate
from prompt_budget_guard.estimator import get_pricing

logger = logging.getLogger(__name__)

Surface = Literal["cli", "vscode", "mcp"]

# ---------------------------------------------------------------------------
# Module-level cost helper (tests import _compute_cost directly)
# ---------------------------------------------------------------------------


def _compute_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Return estimated USD cost for *model* given token counts.

    Looks up the model in the current pricing table; falls back to a
    family-level match (``haiku`` / ``sonnet`` / ``opus``) when an exact
    match is not found.  Returns ``0.0`` for completely unknown models.

    Args:
        model: Model identifier, e.g. ``"claude-sonnet-4-6"`` or ``"gpt-4o"``.
        prompt_tokens: Number of input tokens.
        completion_tokens: Number of output tokens.

    Returns:
        Estimated cost in USD.
    """
    pricing = get_pricing()
    costs = pricing.get(model)
    if costs is None:
        lower = model.lower()
        for family in ("haiku", "sonnet", "opus"):
            if family in lower and family in pricing:
                costs = pricing[family]
                break
    if costs is None and "gpt-4o" in lower:
        costs = pricing.get("gpt-4o")
    if costs is None:
        return 0.0
    return (prompt_tokens / 1_000_000) * costs["in"] + (completion_tokens / 1_000_000) * costs[
        "out"
    ]


# ---------------------------------------------------------------------------
# Public dataclasses
# ---------------------------------------------------------------------------


@dataclass
class UsageRecord:
    """A single persisted API-call record returned by :meth:`UsageTracker.get_records`."""

    id: str
    """UUID4 identifier assigned at insert time."""

    model: str
    """Model identifier, e.g. ``"claude-sonnet-4-6"``."""

    prompt_tokens: int
    """Input token count (stored as ``tokens_in`` in the database)."""

    completion_tokens: int
    """Output token count (stored as ``tokens_out`` in the database)."""

    cost_usd: float
    """Estimated cost in USD."""

    timestamp: str
    """ISO-8601 UTC timestamp string (stored as ``ts`` in the database)."""

    project: str
    """Project label, defaults to ``"default"``."""

    surface: str
    """Originating surface: ``"cli"``, ``"vscode"``, or ``"mcp"``."""

    session_id: str | None
    """Optional session identifier set at :class:`UsageTracker` construction time."""

    prompt_hash: str | None
    """Optional SHA-256 hex digest of the prompt."""

    tags: str
    """JSON-encoded list of tag strings, e.g. ``'["prod", "search"]'``."""

    metadata: str
    """JSON-encoded dict of arbitrary extra fields, e.g. ``'{"request_id": "x"}'``."""

    @property
    def total_tokens(self) -> int:
        """Combined prompt + completion token count."""
        return self.prompt_tokens + self.completion_tokens

    @property
    def total_cost_display(self) -> str:
        """Human-readable cost string, e.g. ``"$0.004725"``."""
        return f"${self.cost_usd:.6f}"


@dataclass
class UsageSummary:
    """Aggregate statistics over a filtered set of :class:`UsageRecord` rows."""

    total_records: int
    """Number of records matched."""

    total_prompt_tokens: int
    """Sum of all input tokens."""

    total_completion_tokens: int
    """Sum of all output tokens."""

    total_cost_usd: float
    """Total estimated cost in USD."""

    models_used: list[str]
    """Sorted list of distinct model identifiers seen."""

    period_start: datetime | None
    """Earliest ``ts`` value in the result set, or ``None`` if empty."""

    period_end: datetime | None
    """Latest ``ts`` value in the result set, or ``None`` if empty."""

    @property
    def total_tokens(self) -> int:
        """Combined input + output token count."""
        return self.total_prompt_tokens + self.total_completion_tokens

    @property
    def average_tokens_per_call(self) -> float:
        """Mean tokens per API call (``0.0`` when no records)."""
        if self.total_records == 0:
            return 0.0
        return self.total_tokens / self.total_records


# Backward-compatible alias for code that imports Summary from this module.
Summary = UsageSummary


@dataclass
class BudgetStatus:
    """Budget-consumption snapshot (kept for backward compatibility)."""

    remaining_tokens: int
    remaining_usd: float
    pct_used: float
    over_budget: bool


@dataclass
class BurnRate:
    """Rolling spend and token-rate metrics (kept for backward compatibility)."""

    daily_usd: float
    weekly_usd: float
    monthly_projected_usd: float
    trend: str
    trend_pct: float
    daily_tokens_in: float
    daily_tokens_out: float


class UsageBudgetExceededError(Exception):
    """Raised by :meth:`UsageTracker.budget_guard` when aggregate limits are breached."""


# ---------------------------------------------------------------------------
# UsageTracker
# ---------------------------------------------------------------------------


class UsageTracker:
    """Log LLM API calls and query usage statistics from a SQLite database.

    The schema is created / migrated automatically on the first construction
    via :mod:`prompt_budget_guard.core.migration`.

    Args:
        db_path: Path to the SQLite file, or ``":memory:"`` for an isolated
                 in-memory database (useful in tests).
        session_id: Optional label stamped on every row inserted by this
                    instance.  Pass ``None`` to store SQL ``NULL``.

    Example::

        tracker = UsageTracker("usage.db", session_id="run-42")
        rid = tracker.record(model="gpt-4o", prompt_tokens=500, completion_tokens=100)
        summary = tracker.summarize(session_id="run-42")
        print(summary.total_cost_usd)
    """

    _TABLE = "usage_log"

    def __init__(
        self,
        db_path: str | Path = "usage.db",
        *,
        session_id: str | None = None,
    ) -> None:
        self.db_path = str(db_path)
        self.session_id = session_id

        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row

        # WAL mode only makes sense for real files.
        if self.db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")

        self._conn.execute("PRAGMA foreign_keys=ON")

        # Auto-create / migrate schema on first use.
        migrate(self._conn)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def record(
        self,
        *,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        project: str = "default",
        surface: Surface = "cli",
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        cost_usd: float | None = None,
        timestamp: datetime | None = None,
        prompt_hash: str | None = None,
    ) -> str:
        """Record a single LLM API call and return its UUID.

        Args:
            model: Model identifier.
            prompt_tokens: Number of input / prompt tokens consumed.
            completion_tokens: Number of output / completion tokens generated.
            project: Logical grouping label.  Defaults to ``"default"``.
            surface: Originating surface — ``"cli"``, ``"vscode"``, or
                     ``"mcp"``.  Defaults to ``"cli"``.
            tags: Optional list of string tags stored as JSON.
            metadata: Optional dict of extra fields stored as JSON.
            cost_usd: Override the auto-computed USD cost.  When ``None`` the
                      cost is derived from the current pricing table.
            timestamp: Override the record timestamp.  Defaults to *now* (UTC).
            prompt_hash: Optional SHA-256 hex digest of the prompt text.

        Returns:
            UUID4 string that uniquely identifies the new record.
        """
        record_id = str(uuid.uuid4())
        ts = (timestamp or datetime.now(tz=UTC)).isoformat()
        cost = (
            cost_usd
            if cost_usd is not None
            else _compute_cost(model, prompt_tokens, completion_tokens)
        )
        self._conn.execute(
            """
            INSERT INTO usage_log
                (id, ts, model, project, tokens_in, tokens_out, cost_usd,
                 prompt_hash, surface, session_id, tags, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_id,
                ts,
                model,
                project,
                prompt_tokens,
                completion_tokens,
                cost,
                prompt_hash,
                surface,
                self.session_id,
                json.dumps(tags or []),
                json.dumps(metadata or {}),
            ),
        )
        self._conn.commit()
        return record_id

    def update_record(
        self,
        record_id: str,
        *,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        cost_usd: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Merge updates into an existing ``usage_log`` row (typically post-call)."""
        row = self._conn.execute(
            "SELECT model, tokens_in, tokens_out, cost_usd, metadata FROM usage_log WHERE id = ?",
            (record_id,),
        ).fetchone()
        if row is None:
            msg = f"No usage_log row with id={record_id!r}"
            raise KeyError(msg)
        ti = int(row["tokens_in"]) if prompt_tokens is None else int(prompt_tokens)
        to_ = int(row["tokens_out"]) if completion_tokens is None else int(completion_tokens)
        meta: dict[str, Any] = json.loads(row["metadata"] or "{}")
        if metadata:
            meta.update(metadata)
        if cost_usd is not None:
            cost = float(cost_usd)
        elif prompt_tokens is not None or completion_tokens is not None:
            cost = _compute_cost(str(row["model"]), ti, to_)
        else:
            cost = float(row["cost_usd"])
        self._conn.execute(
            """
            UPDATE usage_log
            SET tokens_in = ?, tokens_out = ?, cost_usd = ?, metadata = ?
            WHERE id = ?
            """,
            (ti, to_, cost, json.dumps(meta), record_id),
        )
        self._conn.commit()

    def get_records(
        self,
        *,
        limit: int | None = None,
        model: str | None = None,
        project: str | None = None,
        surface: Surface | str | None = None,
        session_id: str | None = None,
        since: datetime | None = None,
    ) -> list[UsageRecord]:
        """Return matching usage records ordered newest-first.

        Args:
            limit: Maximum number of records to return.  ``None`` returns all.
            model: Filter to an exact model identifier.
            project: Filter to a project label.
            surface: Filter to ``cli``, ``vscode``, or ``mcp``.
            session_id: Filter to a specific session label.
            since: Inclusive lower-bound on the record timestamp.

        Returns:
            List of :class:`UsageRecord` instances.
        """
        clauses, params = self._build_clauses(
            model=model,
            project=project,
            surface=surface,
            session_id=session_id,
            since=since,
        )
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        lim = f"LIMIT {limit:d}" if limit is not None else ""
        rows = self._conn.execute(
            f"SELECT * FROM usage_log {where} ORDER BY ts DESC {lim}",
            params,
        ).fetchall()
        return [_row_to_record(r) for r in rows]

    def summarize(
        self,
        *,
        model: str | None = None,
        project: str | None = None,
        surface: Surface | str | None = None,
        session_id: str | None = None,
        since: datetime | None = None,
    ) -> UsageSummary:
        """Return aggregate statistics over matching records.

        Args:
            model: Filter to an exact model identifier.
            project: Filter to a project label.
            surface: Filter to ``cli``, ``vscode``, or ``mcp``.
            session_id: Filter to a specific session label.
            since: Inclusive lower-bound on the record timestamp.

        Returns:
            :class:`UsageSummary` with totals, averages, and period bounds.
        """
        clauses, params = self._build_clauses(
            model=model,
            project=project,
            surface=surface,
            session_id=session_id,
            since=since,
        )
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        row = self._conn.execute(
            f"""
            SELECT
                COUNT(*)                     AS n,
                COALESCE(SUM(tokens_in),  0) AS ti,
                COALESCE(SUM(tokens_out), 0) AS to_,
                COALESCE(SUM(cost_usd), 0.0) AS cost,
                MIN(ts)                      AS t_start,
                MAX(ts)                      AS t_end,
                GROUP_CONCAT(DISTINCT model) AS models
            FROM usage_log {where}
            """,
            params,
        ).fetchone()

        models: list[str] = sorted(row["models"].split(",")) if row["models"] else []
        t_start = datetime.fromisoformat(row["t_start"]) if row["t_start"] else None
        t_end = datetime.fromisoformat(row["t_end"]) if row["t_end"] else None

        return UsageSummary(
            total_records=row["n"],
            total_prompt_tokens=row["ti"],
            total_completion_tokens=row["to_"],
            total_cost_usd=round(row["cost"], 8),
            models_used=models,
            period_start=t_start,
            period_end=t_end,
        )

    def delete_session(self, session_id: str) -> int:
        """Delete all records for *session_id* and return the number removed.

        Args:
            session_id: The session label to purge.

        Returns:
            Number of rows deleted.
        """
        cur = self._conn.execute("DELETE FROM usage_log WHERE session_id = ?", (session_id,))
        self._conn.commit()
        return cur.rowcount

    @contextmanager
    def budget_guard(
        self,
        *,
        max_tokens: int | None = None,
        max_usd: float | None = None,
    ) -> Generator[UsageSummary, None, None]:
        """Context manager that raises :exc:`UsageBudgetExceededError` when limits are exceeded.

        The check is performed **after** the ``with`` block completes, so any
        :meth:`record` calls inside the block are evaluated in aggregate.

        Args:
            max_tokens: Maximum combined token count allowed.
            max_usd: Maximum USD spend allowed.

        Yields:
            :class:`UsageSummary` snapshot taken at context entry (before any
            records are added inside the block).

        Raises:
            UsageBudgetExceededError: If total tokens or USD cost after the block
                exceeds the specified limit.

        Example::

            with tracker.budget_guard(max_tokens=50_000) as pre_summary:
                tracker.record(model="gpt-4o", prompt_tokens=100, completion_tokens=50)
            # UsageBudgetExceededError raised here if 150 tokens > 50_000 (it won't be)
        """
        pre = self.summarize()
        yield pre

        post = self.summarize()
        if max_tokens is not None and post.total_tokens > max_tokens:
            raise UsageBudgetExceededError(
                f"Token budget exceeded: {post.total_tokens} > {max_tokens}",
            )
        if max_usd is not None and post.total_cost_usd > max_usd:
            raise UsageBudgetExceededError(
                f"USD budget exceeded: ${post.total_cost_usd:.6f} > ${max_usd:.6f}",
            )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_clauses(
        self,
        *,
        model: str | None,
        project: str | None = None,
        surface: Surface | str | None = None,
        session_id: str | None,
        since: datetime | None,
    ) -> tuple[list[str], list[object]]:
        clauses: list[str] = []
        params: list[object] = []
        if model is not None:
            clauses.append("model = ?")
            params.append(model)
        if project is not None:
            clauses.append("project = ?")
            params.append(project)
        if surface is not None:
            clauses.append("surface = ?")
            params.append(str(surface))
        if session_id is not None:
            clauses.append("session_id = ?")
            params.append(session_id)
        if since is not None:
            clauses.append("ts >= ?")
            params.append(since.isoformat())
        return clauses, params


def _row_to_record(row: sqlite3.Row) -> UsageRecord:
    """Convert a raw :class:`sqlite3.Row` from ``usage_log`` to a :class:`UsageRecord`."""
    return UsageRecord(
        id=row["id"],
        model=row["model"],
        prompt_tokens=row["tokens_in"],
        completion_tokens=row["tokens_out"],
        cost_usd=row["cost_usd"],
        timestamp=row["ts"],
        project=row["project"],
        surface=row["surface"],
        session_id=row["session_id"],
        prompt_hash=row["prompt_hash"],
        tags=row["tags"],
        metadata=row["metadata"],
    )
