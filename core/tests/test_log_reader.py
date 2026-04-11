"""Tests for :mod:`prompt_budget_guard.log_reader`."""

from __future__ import annotations

import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest

from prompt_budget_guard.log_reader import (
    ClaudeLogReader,
    find_sessions,
    import_sessions_to_tracker,
    parse_session,
)
from prompt_budget_guard.tracker import UsageTracker


def _roots(tmp: Path) -> tuple[Path, Path]:
    return (tmp / "claude" / "projects", tmp / "config" / "claude" / "projects")


def _write_jsonl(path: Path, lines: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for obj in lines:
            fh.write(json.dumps(obj) + "\n")


def test_find_sessions_returns_meta_sorted(tmp_path: Path) -> None:
    r = _roots(tmp_path)
    f1 = r[0] / "proj-a" / "sess-1.jsonl"
    f2 = r[1] / "proj-b" / "sess-2.jsonl"
    _write_jsonl(f1, [{"type": "summary"}])
    time.sleep(0.02)
    _write_jsonl(f2, [{"type": "summary"}])
    metas = find_sessions(roots=r)
    assert len(metas) == 2
    assert metas[0].last_modified >= metas[1].last_modified
    ids = {m.session_id for m in metas}
    assert ids == {"sess-1", "sess-2"}


def test_parse_session_skips_summary_and_extracts_tokens(tmp_path: Path) -> None:
    p = tmp_path / "log.jsonl"
    lines = [
        {"type": "summary", "foo": 1},
        {"type": "event", "message": {"role": "user", "content": "hi"}},
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "model": "claude-sonnet-4-6",
                "timestamp": "2026-01-15T12:00:00+00:00",
                "input_tokens": 100,
                "cache_creation_input_tokens": 20,
                "cache_read_input_tokens": 30,
                "output_tokens": 40,
            },
        },
    ]
    _write_jsonl(p, lines)
    st = parse_session(p)
    assert st.total_in == 100 + 20 + 30
    assert st.total_out == 40
    assert st.cache_hits == 30
    assert st.cache_misses == 100 + 20
    assert st.cost_usd > 0
    assert "claude-sonnet-4-6" in st.model_breakdown


def test_cache_read_and_creation_multipliers(tmp_path: Path) -> None:
    def one_line(**tok: int) -> float:
        p = tmp_path / "one.jsonl"
        _write_jsonl(
            p,
            [
                {
                    "message": {
                        "role": "assistant",
                        "model": "claude-sonnet-4-6",
                        "timestamp": "2026-01-15T16:00:00+00:00",
                        **tok,
                    },
                },
            ],
        )
        return parse_session(p).cost_usd

    base = one_line(input_tokens=1000, output_tokens=0)
    read_only = one_line(cache_read_input_tokens=1000, output_tokens=0)
    create_only = one_line(cache_creation_input_tokens=1000, output_tokens=0)
    assert read_only < base * 0.5
    assert create_only > base * 0.5


def test_parse_session_nested_usage(tmp_path: Path) -> None:
    p = tmp_path / "nested.jsonl"
    _write_jsonl(
        p,
        [
            {
                "message": {
                    "role": "assistant",
                    "usage": {
                        "model": "claude-haiku-4-5",
                        "input_tokens": 10,
                        "cache_read_input_tokens": 5,
                        "output_tokens": 2,
                        "timestamp": "2026-01-15T13:00:00+00:00",
                    },
                },
            },
        ],
    )
    st = parse_session(p)
    assert st.total_in == 15
    assert st.total_out == 2


def test_import_to_tracker_dedupes_by_session_id(tmp_path: Path) -> None:
    r = _roots(tmp_path)
    f = r[0] / "myapp" / "abc-123.jsonl"
    _write_jsonl(
        f,
        [
            {
                "message": {
                    "role": "assistant",
                    "model": "claude-sonnet-4-6",
                    "timestamp": "2026-01-15T14:00:00+00:00",
                    "input_tokens": 50,
                    "output_tokens": 10,
                },
            },
        ],
    )
    db = tmp_path / "u.db"
    tr = UsageTracker(db)
    n1 = import_sessions_to_tracker(tr, roots=r)
    n2 = import_sessions_to_tracker(tr, roots=r)
    assert n1 == 1
    assert n2 == 0
    rows = tr.get_records(limit=10)
    assert len(rows) == 1
    assert rows[0].project == "myapp"
    assert rows[0].metadata
    meta = json.loads(rows[0].metadata)
    assert meta.get("source") == "claude_jsonl"
    assert meta.get("session_id") == "abc-123"


@pytest.mark.skipif(
    importlib.util.find_spec("watchdog") is None,
    reason="watchdog not installed",
)
def test_watch_session_debounce_callback(tmp_path: Path) -> None:
    p = tmp_path / "tail.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("", encoding="utf-8")
    received: list[int] = []

    def cb(delta) -> None:
        received.append(delta.total_in + delta.total_out)

    reader = ClaudeLogReader(roots=_roots(tmp_path))

    def run_watch() -> None:
        reader.watch_session(p, cb, debounce_ms=200)

    th = threading.Thread(target=run_watch, daemon=True)
    th.start()
    time.sleep(0.35)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "message": {
                        "role": "assistant",
                        "model": "claude-sonnet-4-6",
                        "timestamp": "2026-01-15T15:00:00+00:00",
                        "input_tokens": 5,
                        "output_tokens": 1,
                    },
                },
            )
            + "\n",
        )
    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline and received != [6]:
        time.sleep(0.05)
    reader.stop()
    th.join(timeout=8)
    assert received == [6]
