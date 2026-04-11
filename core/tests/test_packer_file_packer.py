"""Tests for :class:`prompt_budget_guard.packer.ContextPacker` (file packing)."""

from __future__ import annotations

from pathlib import Path

from prompt_budget_guard.packer import ContextPacker


def test_score_relevance_empty_query_returns_zeros(tmp_path: Path) -> None:
    a = tmp_path / "a.py"
    a.write_text("def foo():\n    return 1\n", encoding="utf-8")
    packer = ContextPacker(model="gpt-4o")
    scores = packer.score_relevance([a], query="   \n\t  ")
    assert scores == [(a, 0.0)]


def test_pack_respects_budget_and_pins(tmp_path: Path) -> None:
    small = tmp_path / "small.py"
    big = tmp_path / "big.py"
    small.write_text("x = 1\n", encoding="utf-8")
    big.write_text(("word " * 5000).strip(), encoding="utf-8")
    packer = ContextPacker(model="gpt-4o")
    result = packer.pack([small, big], budget_tokens=50, query="word", pinned=[small])
    assert small in result.included
    assert result.total_tokens <= 50 or big in result.dropped


def test_read_file_skips_oversized(tmp_path: Path) -> None:
    p = tmp_path / "huge.py"
    p.write_bytes(b"x" * 20)
    packer = ContextPacker(model="gpt-4o", max_file_bytes=10)
    content, syms = packer._read_file(p)
    assert content == ""
    assert syms == []


def test_read_file_missing_path(tmp_path: Path) -> None:
    packer = ContextPacker(model="gpt-4o")
    content, syms = packer._read_file(tmp_path / "nope.py")
    assert content == ""
    assert syms == []
