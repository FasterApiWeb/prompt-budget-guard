"""Build ``dashboard_data.json`` for the static spend dashboard."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from prompt_budget_guard.tracker import UsageRecord, UsageTracker


@dataclass
class DashboardPayload:
    generated_at: str
    spend_today_usd: float
    spend_week_usd: float
    spend_month_usd: float
    daily_cost_by_model: list[dict[str, Any]]
    surface_pct: dict[str, float]
    project_spend_usd: list[dict[str, Any]]
    budget_status: list[dict[str, Any]]
    recent_calls: list[dict[str, Any]]


def _parse_ts(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _in_range(ts: str, start: datetime, end: datetime) -> bool:
    t = _parse_ts(ts)
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    return start <= t <= end


def _sum_cost(records: Iterable[UsageRecord], start: datetime, end: datetime) -> float:
    total = 0.0
    for r in records:
        if _in_range(r.timestamp, start, end):
            total += float(r.cost_usd)
    return round(total, 6)


def build_dashboard_payload(tracker: UsageTracker) -> dict[str, Any]:
    now = datetime.now(tz=UTC)
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_week = start_today - timedelta(days=6)
    start_month = start_today - timedelta(days=29)
    start_chart = start_today - timedelta(days=29)

    all_rows = tracker.get_records(limit=50_000)
    rows = list(all_rows)

    spend_today = _sum_cost(rows, start_today, now)
    spend_week = _sum_cost(rows, start_week, now)
    spend_month = _sum_cost(rows, start_month, now)

    # 30-day daily cost by model: {date: {model: cost}}
    by_day_model: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in rows:
        t = _parse_ts(r.timestamp)
        if t.tzinfo is None:
            t = t.replace(tzinfo=UTC)
        if t < start_chart or t > now:
            continue
        day = t.date().isoformat()
        by_day_model[day][r.model] += float(r.cost_usd)

    models: set[str] = set()
    for d in by_day_model.values():
        models.update(d.keys())
    model_list = sorted(models)

    # Full 30-day spine so the burn chart always has a stable x-axis (incl. empty DB).
    day_labels: list[str] = []
    cur_d = start_chart.date()
    end_d = now.date()
    while cur_d <= end_d:
        day_labels.append(cur_d.isoformat())
        cur_d += timedelta(days=1)

    daily_cost_by_model: list[dict[str, Any]] = []
    for day in day_labels:
        row: dict[str, Any] = {"date": day}
        per_model = by_day_model.get(day, {})
        for m in model_list:
            row[m] = round(per_model.get(m, 0.0), 6)
        daily_cost_by_model.append(row)

    surface_cost: defaultdict[str, float] = defaultdict(float)
    for r in rows:
        if _in_range(r.timestamp, start_month, now):
            surface_cost[r.surface] += float(r.cost_usd)
    surf_total = sum(surface_cost.values())
    if surf_total <= 0:
        surface_pct: dict[str, float] = {"(no data)": 100.0}
    else:
        surface_pct = {k: round(v / surf_total * 100.0, 2) for k, v in surface_cost.items()}

    project_cost: defaultdict[str, float] = defaultdict(float)
    for r in rows:
        if _in_range(r.timestamp, start_month, now):
            project_cost[r.project] += float(r.cost_usd)
    project_spend = [
        {"project": k, "spend_usd": round(v, 6)}
        for k, v in sorted(project_cost.items(), key=lambda x: -x[1])[:20]
    ]
    if not project_spend:
        project_spend = [{"project": "(no data)", "spend_usd": 0.0}]

    budget_status: list[dict[str, Any]] = []
    cur = tracker._conn.execute("SELECT project, period, limit_tokens FROM budgets").fetchall()
    for b in cur:
        proj = b["project"]
        limit_tok = int(b["limit_tokens"] or 0)
        summ = tracker.summarize(project=proj, since=start_today)
        used = summ.total_tokens
        pct = (used / limit_tok * 100.0) if limit_tok > 0 else 0.0
        budget_status.append(
            {
                "project": proj,
                "period": b["period"],
                "limit_tokens": limit_tok,
                "used_tokens": used,
                "pct": round(pct, 2),
                "over_80": pct > 80.0,
            }
        )

    recent_calls = []
    for r in rows[:200]:
        recent_calls.append(
            {
                "timestamp": r.timestamp,
                "model": r.model,
                "tokens_in": r.prompt_tokens,
                "tokens_out": r.completion_tokens,
                "cost_usd": round(float(r.cost_usd), 6),
                "project": r.project,
                "surface": r.surface,
            }
        )

    payload = DashboardPayload(
        generated_at=now.isoformat(),
        spend_today_usd=round(spend_today, 6),
        spend_week_usd=round(spend_week, 6),
        spend_month_usd=round(spend_month, 6),
        daily_cost_by_model=daily_cost_by_model,
        surface_pct=dict(surface_pct),
        project_spend_usd=project_spend,
        budget_status=budget_status,
        recent_calls=recent_calls,
    )
    return asdict(payload)


def write_dashboard_data(tracker: UsageTracker, path: str) -> None:
    data = build_dashboard_payload(tracker)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
