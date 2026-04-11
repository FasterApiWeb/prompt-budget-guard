"""Tests for :meth:`PromptCompressor.get_cache_hints`."""

from __future__ import annotations

from prompt_budget_guard.compressor import PromptCompressor, Strategy
from prompt_budget_guard.estimator import TokenEstimator

LONG_TEXT = " ".join(["This is a sentence with several words in it."] * 220)


def test_get_cache_hints_single_static_block() -> None:
    est = TokenEstimator(model="gpt-4o")
    assert est.count_tokens(LONG_TEXT) >= 2048
    pc = PromptCompressor(target_tokens=500, model="gpt-4o", strategy=Strategy.TRUNCATE)
    hints = pc.get_cache_hints(LONG_TEXT)
    assert hints
    assert hints[0].tokens >= 2048


def test_get_cache_hints_with_headings_splits() -> None:
    block = LONG_TEXT + "\n\n## Section two\n\n" + LONG_TEXT
    pc = PromptCompressor(target_tokens=500, model="gpt-4o", strategy=Strategy.TRUNCATE)
    hints = pc.get_cache_hints(block)
    assert len(hints) >= 1


def test_get_cache_hints_skips_dynamic_template() -> None:
    dyn = LONG_TEXT + "\nHello {{user_name}} more text " + LONG_TEXT
    pc = PromptCompressor(target_tokens=500, model="gpt-4o", strategy=Strategy.TRUNCATE)
    hints = pc.get_cache_hints(dyn)
    assert hints == []
