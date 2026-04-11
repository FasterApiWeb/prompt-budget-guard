"""Persistent token usage tracking backed by SQLite."""

from __future__ import annotations

import datetime
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Generator, Iterable

import sqlite_utils


@dataclass
class UsageRecord:
    """A single token-usage event."""

    id: str
    timestamp: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float
    session_id: str
    tags: str  # JSON array stored as text
    metadata: str  # JSON object stored as text

    @property
    def total_cost_display(self) -> str:
        return f"${self.cost_usd:.6f}"


@dataclass
class UsageSummary:
    """Aggregate usage statistics over a set of records."""

    total_records: int
    total_prompt_tokens: int
    total_completion_tokens: int
    total_tokens: int
    total_cost_usd: float
    models_used: list[str]
    period_start: str | None
    period_end: str | None

    @property
    def average_tokens_per_call(self) -> float:
        if self.total_records == 0:
            return 0.0
        return self.total_tokens / self.total_records


# Cost per 1M tokens (input, output) in USD – update as pricing changes
_MODEL_COSTS: dict[str, tuple[float, float]] = {
    "gpt-4o": (5.00, 15.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4-turbo": (10.00, 30.00),
    "gpt-4": (30.00, 60.00),
    "gpt-3.5-turbo": (0.50, 1.50),
    "o1": (15.00, 60.00),
    "o1-mini": (3.00, 12.00),
    "claude-3-5-sonnet-20241022": (3.00, 15.00),
    "claude-3-5-haiku-20241022": (0.80, 4.00),
    "claude-3-opus-20240229": (15.00, 75.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-opus-4-6": (15.00, 75.00),
    "claude-haiku-4-5-20251001": (0.80, 4.00),
}


def _compute_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Return estimated cost in USD for a given model and token counts."""
    costs = _MODEL_COSTS.get(model)
    if costs is None:
        # Search by prefix
        for prefix, (inp, out) in _MODEL_COSTS.items():
            if model.startswith(prefix):
                costs = (inp, out)
                break
    if costs is None:
        return 0.0
    input_cost_per_m, output_cost_per_m = costs
    return (prompt_tokens / 1_000_000) * input_cost_per_m + (
        completion_tokens / 1_000_000
    ) * output_cost_per_m


class UsageTracker:
    """Track LLM token usage persistently in a SQLite database.

    Example::

        tracker = UsageTracker("usage.db")
        tracker.record(model="gpt-4o", prompt_tokens=100, completion_tokens=50)
        summary = tracker.summarize()
        print(summary.total_cost_usd)
    """

    TABLE = "usage"

    def __init__(
        self,
        db_path: str | Path = "usage.db",
        *,
        session_id: str | None = None,
    ) -> None:
        """
        Args:
            db_path: Path to the SQLite database file.
                Use ``:memory:`` for an in-memory database (testing).
            session_id: Optional identifier for the current session.
                Defaults to a random UUID.
        """
        self.db_path = Path(db_path) if db_path != ":memory:" else db_path  # type: ignore[arg-type]
        self.session_id = session_id or str(uuid.uuid4())
        self._db = sqlite_utils.Database(db_path)
        self._ensure_schema()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def record(
        self,
        *,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        tags: list[str] | None = None,
        metadata: dict | None = None,
        cost_usd: float | None = None,
        timestamp: datetime.datetime | None = None,
    ) -> str:
        """Insert a usage record and return its ID.

        Args:
            model: Model identifier (e.g. ``"gpt-4o"``).
            prompt_tokens: Number of input/prompt tokens consumed.
            completion_tokens: Number of output/completion tokens generated.
            tags: Optional list of string labels for filtering.
            metadata: Arbitrary JSON-serialisable metadata.
            cost_usd: Override the computed cost. If omitted, cost is
                computed from the built-in pricing table.
            timestamp: Override the event timestamp (defaults to now UTC).

        Returns:
            The UUID string of the newly created record.
        """
        import json

        record_id = str(uuid.uuid4())
        ts = (timestamp or datetime.datetime.utcnow()).isoformat()
        total = prompt_tokens + completion_tokens
        cost = cost_usd if cost_usd is not None else _compute_cost(
            model, prompt_tokens, completion_tokens
        )

        self._db[self.TABLE].insert(  # type: ignore[index]
            {
                "id": record_id,
                "timestamp": ts,
                "model": model,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total,
                "cost_usd": cost,
                "session_id": self.session_id,
                "tags": json.dumps(tags or []),
                "metadata": json.dumps(metadata or {}),
            }
        )
        return record_id

    def record_from_response(self, response: object, *, model: str | None = None) -> str:
        """Record usage from an Anthropic or OpenAI SDK response object.

        Supports:
        - ``anthropic.types.Message`` (has ``.usage.input_tokens``)
        - OpenAI ``ChatCompletion`` (has ``.usage.prompt_tokens``)

        Args:
            response: The raw SDK response object.
            model: Override the model name extracted from the response.

        Returns:
            The UUID string of the newly created record.
        """
        usage = getattr(response, "usage", None)
        if usage is None:
            raise ValueError("Response object has no .usage attribute")

        detected_model: str = model or getattr(response, "model", "unknown")

        # Anthropic SDK
        if hasattr(usage, "input_tokens"):
            return self.record(
                model=detected_model,
                prompt_tokens=usage.input_tokens,
                completion_tokens=usage.output_tokens,
            )

        # OpenAI SDK
        if hasattr(usage, "prompt_tokens"):
            return self.record(
                model=detected_model,
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
            )

        raise ValueError(f"Unrecognised usage object type: {type(usage)}")

    def summarize(
        self,
        *,
        model: str | None = None,
        session_id: str | None = None,
        since: datetime.datetime | None = None,
        until: datetime.datetime | None = None,
        tags: list[str] | None = None,
    ) -> UsageSummary:
        """Return aggregate statistics, optionally filtered.

        Args:
            model: Only include records for this model.
            session_id: Only include records for this session.
            since: Only include records at or after this timestamp (UTC).
            until: Only include records before or at this timestamp (UTC).
            tags: Only include records that have ALL of these tags.
        """
        rows = list(self._query_records(model=model, session_id=session_id, since=since, until=until, tags=tags))

        if not rows:
            return UsageSummary(
                total_records=0,
                total_prompt_tokens=0,
                total_completion_tokens=0,
                total_tokens=0,
                total_cost_usd=0.0,
                models_used=[],
                period_start=None,
                period_end=None,
            )

        timestamps = [r["timestamp"] for r in rows]
        return UsageSummary(
            total_records=len(rows),
            total_prompt_tokens=sum(r["prompt_tokens"] for r in rows),
            total_completion_tokens=sum(r["completion_tokens"] for r in rows),
            total_tokens=sum(r["total_tokens"] for r in rows),
            total_cost_usd=sum(r["cost_usd"] for r in rows),
            models_used=sorted({r["model"] for r in rows}),
            period_start=min(timestamps),
            period_end=max(timestamps),
        )

    def get_records(
        self,
        *,
        model: str | None = None,
        session_id: str | None = None,
        since: datetime.datetime | None = None,
        until: datetime.datetime | None = None,
        limit: int = 100,
    ) -> list[UsageRecord]:
        """Fetch individual records, newest first."""
        rows = list(
            self._query_records(
                model=model, session_id=session_id, since=since, until=until
            )
        )
        rows.sort(key=lambda r: r["timestamp"], reverse=True)
        return [self._row_to_record(r) for r in rows[:limit]]

    def delete_session(self, session_id: str) -> int:
        """Delete all records for *session_id*. Returns count deleted."""
        table = self._db[self.TABLE]  # type: ignore[index]
        before = table.count
        table.delete_where("session_id = ?", [session_id])
        return before - table.count

    def export_csv(self, path: str | Path) -> None:
        """Export all records to a CSV file."""
        import csv

        records = self.get_records(limit=10_000_000)
        path = Path(path)
        with path.open("w", newline="") as fh:
            if not records:
                return
            writer = csv.DictWriter(fh, fieldnames=list(records[0].__dataclass_fields__))
            writer.writeheader()
            for rec in records:
                writer.writerow(rec.__dict__)

    @contextmanager
    def budget_guard(
        self,
        max_tokens: int,
        *,
        model: str | None = None,
        session_id: str | None = None,
        since: datetime.datetime | None = None,
    ) -> Generator[UsageSummary, None, None]:
        """Context manager that raises if cumulative usage exceeds *max_tokens*.

        Example::

            with tracker.budget_guard(max_tokens=100_000, model="gpt-4o") as summary:
                # make LLM calls …
                tracker.record(model="gpt-4o", prompt_tokens=50, completion_tokens=10)
        """
        summary = self.summarize(model=model, session_id=session_id, since=since)
        yield summary
        updated = self.summarize(model=model, session_id=session_id, since=since)
        if updated.total_tokens > max_tokens:
            raise BudgetExceededError(
                f"Token budget exceeded: used {updated.total_tokens:,} of "
                f"{max_tokens:,} tokens (${updated.total_cost_usd:.4f} USD)"
            )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _ensure_schema(self) -> None:
        if self.TABLE not in self._db.table_names():
            self._db[self.TABLE].create(  # type: ignore[index]
                {
                    "id": str,
                    "timestamp": str,
                    "model": str,
                    "prompt_tokens": int,
                    "completion_tokens": int,
                    "total_tokens": int,
                    "cost_usd": float,
                    "session_id": str,
                    "tags": str,
                    "metadata": str,
                },
                pk="id",
            )
            self._db[self.TABLE].create_index(["model"])  # type: ignore[index]
            self._db[self.TABLE].create_index(["session_id"])  # type: ignore[index]
            self._db[self.TABLE].create_index(["timestamp"])  # type: ignore[index]

    def _query_records(
        self,
        *,
        model: str | None,
        session_id: str | None,
        since: datetime.datetime | None,
        until: datetime.datetime | None,
        tags: list[str] | None = None,
    ) -> Iterable[dict]:
        where_clauses: list[str] = []
        params: list[object] = []

        if model:
            where_clauses.append("model = ?")
            params.append(model)
        if session_id:
            where_clauses.append("session_id = ?")
            params.append(session_id)
        if since:
            where_clauses.append("timestamp >= ?")
            params.append(since.isoformat())
        if until:
            where_clauses.append("timestamp <= ?")
            params.append(until.isoformat())

        where = " AND ".join(where_clauses) if where_clauses else None
        rows = (
            self._db[self.TABLE].rows_where(where, params)  # type: ignore[index]
            if where
            else self._db[self.TABLE].rows  # type: ignore[index]
        )

        if tags:
            import json

            rows = (r for r in rows if all(t in json.loads(r["tags"]) for t in tags))

        return rows

    @staticmethod
    def _row_to_record(row: dict) -> UsageRecord:
        return UsageRecord(**row)


class BudgetExceededError(Exception):
    """Raised when a token budget is exceeded."""
