"""Tests for prompt_budget_guard.tracker."""

from __future__ import annotations

import datetime

import pytest

from prompt_budget_guard.tracker import (
    BudgetExceededError,
    UsageRecord,
    UsageSummary,
    UsageTracker,
    _compute_cost,
)


@pytest.fixture()
def tracker() -> UsageTracker:
    """In-memory tracker for isolated tests."""
    return UsageTracker(":memory:")


class TestComputeCost:
    def test_known_model_returns_nonzero(self) -> None:
        cost = _compute_cost("gpt-4o", 1_000_000, 1_000_000)
        assert cost > 0.0

    def test_unknown_model_returns_zero(self) -> None:
        cost = _compute_cost("totally-unknown-llm", 1_000, 1_000)
        assert cost == 0.0

    def test_zero_tokens_returns_zero(self) -> None:
        cost = _compute_cost("gpt-4o", 0, 0)
        assert cost == 0.0

    def test_prompt_tokens_cost_less_than_completion(self) -> None:
        # gpt-4o: input $5/M, output $15/M
        input_only = _compute_cost("gpt-4o", 1_000_000, 0)
        output_only = _compute_cost("gpt-4o", 0, 1_000_000)
        assert output_only > input_only

    def test_claude_model_prefix_lookup(self) -> None:
        cost = _compute_cost("claude-sonnet-4-6", 100_000, 10_000)
        assert cost > 0.0


class TestUsageTracker:
    # ------------------------------------------------------------------
    # record()
    # ------------------------------------------------------------------

    def test_record_returns_uuid(self, tracker: UsageTracker) -> None:
        record_id = tracker.record(
            model="gpt-4o", prompt_tokens=100, completion_tokens=50
        )
        assert isinstance(record_id, str)
        assert len(record_id) == 36  # UUID4 format

    def test_record_persists(self, tracker: UsageTracker) -> None:
        tracker.record(model="gpt-4o", prompt_tokens=100, completion_tokens=50)
        records = tracker.get_records()
        assert len(records) == 1

    def test_record_computes_total_tokens(self, tracker: UsageTracker) -> None:
        tracker.record(model="gpt-4o", prompt_tokens=100, completion_tokens=50)
        records = tracker.get_records()
        assert records[0].total_tokens == 150

    def test_record_with_tags(self, tracker: UsageTracker) -> None:
        import json

        tracker.record(
            model="gpt-4o",
            prompt_tokens=10,
            completion_tokens=5,
            tags=["prod", "search"],
        )
        records = tracker.get_records()
        assert json.loads(records[0].tags) == ["prod", "search"]

    def test_record_with_metadata(self, tracker: UsageTracker) -> None:
        import json

        tracker.record(
            model="gpt-4o",
            prompt_tokens=10,
            completion_tokens=5,
            metadata={"request_id": "abc123"},
        )
        records = tracker.get_records()
        assert json.loads(records[0].metadata)["request_id"] == "abc123"

    def test_record_cost_override(self, tracker: UsageTracker) -> None:
        tracker.record(
            model="gpt-4o",
            prompt_tokens=100,
            completion_tokens=50,
            cost_usd=0.9999,
        )
        records = tracker.get_records()
        assert records[0].cost_usd == pytest.approx(0.9999)

    def test_record_timestamp_override(self, tracker: UsageTracker) -> None:
        ts = datetime.datetime(2024, 1, 15, 10, 30, 0)
        tracker.record(
            model="gpt-4o",
            prompt_tokens=10,
            completion_tokens=5,
            timestamp=ts,
        )
        records = tracker.get_records()
        assert "2024-01-15" in records[0].timestamp

    # ------------------------------------------------------------------
    # summarize()
    # ------------------------------------------------------------------

    def test_summarize_empty_db(self, tracker: UsageTracker) -> None:
        summary = tracker.summarize()
        assert summary.total_records == 0
        assert summary.total_tokens == 0
        assert summary.total_cost_usd == 0.0

    def test_summarize_counts_all_records(self, tracker: UsageTracker) -> None:
        for _ in range(5):
            tracker.record(model="gpt-4o", prompt_tokens=10, completion_tokens=5)
        summary = tracker.summarize()
        assert summary.total_records == 5

    def test_summarize_sums_tokens(self, tracker: UsageTracker) -> None:
        tracker.record(model="gpt-4o", prompt_tokens=100, completion_tokens=50)
        tracker.record(model="gpt-4o", prompt_tokens=200, completion_tokens=100)
        summary = tracker.summarize()
        assert summary.total_prompt_tokens == 300
        assert summary.total_completion_tokens == 150
        assert summary.total_tokens == 450

    def test_summarize_filter_by_model(self, tracker: UsageTracker) -> None:
        tracker.record(model="gpt-4o", prompt_tokens=100, completion_tokens=50)
        tracker.record(model="gpt-3.5-turbo", prompt_tokens=200, completion_tokens=100)
        summary = tracker.summarize(model="gpt-4o")
        assert summary.total_records == 1
        assert "gpt-3.5-turbo" not in summary.models_used

    def test_summarize_filter_by_session(self, tracker: UsageTracker) -> None:
        t1 = UsageTracker(":memory:", session_id="session-A")
        t1.record(model="gpt-4o", prompt_tokens=100, completion_tokens=50)
        t1.record(model="gpt-4o", prompt_tokens=200, completion_tokens=100)
        summary = t1.summarize(session_id="session-A")
        assert summary.total_records == 2

    def test_summarize_since_filter(self, tracker: UsageTracker) -> None:
        old_ts = datetime.datetime(2023, 1, 1)
        new_ts = datetime.datetime(2025, 6, 1)
        tracker.record(
            model="gpt-4o", prompt_tokens=10, completion_tokens=5, timestamp=old_ts
        )
        tracker.record(
            model="gpt-4o", prompt_tokens=20, completion_tokens=10, timestamp=new_ts
        )
        summary = tracker.summarize(since=datetime.datetime(2025, 1, 1))
        assert summary.total_records == 1

    def test_summarize_models_used(self, tracker: UsageTracker) -> None:
        tracker.record(model="gpt-4o", prompt_tokens=10, completion_tokens=5)
        tracker.record(model="claude-sonnet-4-6", prompt_tokens=10, completion_tokens=5)
        summary = tracker.summarize()
        assert set(summary.models_used) == {"gpt-4o", "claude-sonnet-4-6"}

    def test_summarize_average_tokens(self, tracker: UsageTracker) -> None:
        tracker.record(model="gpt-4o", prompt_tokens=100, completion_tokens=0)
        tracker.record(model="gpt-4o", prompt_tokens=300, completion_tokens=0)
        summary = tracker.summarize()
        assert summary.average_tokens_per_call == pytest.approx(200.0)

    def test_summarize_period_start_end(self, tracker: UsageTracker) -> None:
        t1 = datetime.datetime(2024, 1, 1)
        t2 = datetime.datetime(2024, 6, 1)
        tracker.record(model="gpt-4o", prompt_tokens=10, completion_tokens=5, timestamp=t1)
        tracker.record(model="gpt-4o", prompt_tokens=10, completion_tokens=5, timestamp=t2)
        summary = tracker.summarize()
        assert summary.period_start is not None
        assert summary.period_end is not None
        assert summary.period_start < summary.period_end

    # ------------------------------------------------------------------
    # get_records()
    # ------------------------------------------------------------------

    def test_get_records_limit(self, tracker: UsageTracker) -> None:
        for _ in range(10):
            tracker.record(model="gpt-4o", prompt_tokens=1, completion_tokens=1)
        records = tracker.get_records(limit=5)
        assert len(records) == 5

    def test_get_records_returns_usage_records(self, tracker: UsageTracker) -> None:
        tracker.record(model="gpt-4o", prompt_tokens=10, completion_tokens=5)
        records = tracker.get_records()
        assert all(isinstance(r, UsageRecord) for r in records)

    # ------------------------------------------------------------------
    # delete_session()
    # ------------------------------------------------------------------

    def test_delete_session_removes_records(self, tracker: UsageTracker) -> None:
        t = UsageTracker(":memory:", session_id="del-session")
        t.record(model="gpt-4o", prompt_tokens=10, completion_tokens=5)
        t.record(model="gpt-4o", prompt_tokens=20, completion_tokens=10)
        deleted = t.delete_session("del-session")
        assert deleted == 2
        assert t.summarize(session_id="del-session").total_records == 0

    # ------------------------------------------------------------------
    # budget_guard()
    # ------------------------------------------------------------------

    def test_budget_guard_ok(self, tracker: UsageTracker) -> None:
        with tracker.budget_guard(max_tokens=1_000_000):
            tracker.record(model="gpt-4o", prompt_tokens=100, completion_tokens=50)

    def test_budget_guard_raises_when_exceeded(self, tracker: UsageTracker) -> None:
        with pytest.raises(BudgetExceededError):
            with tracker.budget_guard(max_tokens=5):
                tracker.record(model="gpt-4o", prompt_tokens=100, completion_tokens=50)

    def test_budget_guard_yields_summary(self, tracker: UsageTracker) -> None:
        with tracker.budget_guard(max_tokens=1_000_000) as summary:
            assert isinstance(summary, UsageSummary)

    # ------------------------------------------------------------------
    # UsageRecord display helpers
    # ------------------------------------------------------------------

    def test_total_cost_display_format(self, tracker: UsageTracker) -> None:
        tracker.record(model="gpt-4o", prompt_tokens=1_000_000, completion_tokens=0)
        records = tracker.get_records()
        display = records[0].total_cost_display
        assert display.startswith("$")
