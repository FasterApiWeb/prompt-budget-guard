"""Tests for :mod:`prompt_budget_guard.interceptor` and pre-send :exc:`BudgetExceededError`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from prompt_budget_guard.exceptions import BudgetExceededError
from prompt_budget_guard.interceptor import (
    ClaudeInterceptor,
    parse_claude_argv,
    parse_claude_output_for_usage,
)
from prompt_budget_guard.tracker import UsageTracker


def test_parse_claude_argv_system_and_prompt() -> None:
    text, model = parse_claude_argv(
        ["--system-prompt", "You are X", "-p", "Hello", "--model", "sonnet"],
    )
    assert "You are X" in text
    assert "Hello" in text
    assert model == "claude-sonnet-4-6"


def test_parse_claude_output_for_usage_last_line() -> None:
    out = 'noise\n{"input_tokens": 10, "output_tokens": 3}\n'
    u = parse_claude_output_for_usage(out)
    assert u == (10, 3)


def test_wrap_call_budget_exceeded() -> None:
    tr = UsageTracker(":memory:")
    inc = ClaudeInterceptor(tracker=tr, claude_executable="false")
    with pytest.raises(BudgetExceededError) as ei:
        inc.wrap_call(["-p", "x " * 5000, "--model", "sonnet"], budget_tokens=1)
    assert "tokens > 1 limit" in str(ei.value)
    assert ei.value.estimate.token_count > 1


def test_wrap_call_updates_tracker(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "claude"
    fake.write_text(
        "#!/bin/sh\n"
        'echo \'{"input_tokens": 20, "output_tokens": 5}\'\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    tr = UsageTracker(":memory:")
    inc = ClaudeInterceptor(tracker=tr, claude_executable=str(fake))
    res = inc.wrap_call(
        ["-p", "short prompt", "--model", "haiku"],
        budget_tokens=None,
        stream_stdout=False,
    )
    assert res.actual_tokens == 25
    rows = tr.get_records(limit=1)
    assert rows[0].prompt_tokens == 20
    assert rows[0].completion_tokens == 5
    meta = json.loads(rows[0].metadata)
    assert meta["status"] == "complete"
