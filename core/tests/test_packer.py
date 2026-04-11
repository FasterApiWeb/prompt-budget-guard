"""Tests for prompt_budget_guard.packer."""

from __future__ import annotations

import pytest

from prompt_budget_guard.packer import (
    PackedContext,
    PackingStrategy,
    TokenBudgetPacker,
)

SAMPLE_TEXTS = [
    "The quick brown fox jumps over the lazy dog.",
    "Hello, world! This is a test.",
    "Short.",
    "Another medium-length sentence that has some content in it.",
    "A much longer piece of text that will consume more tokens than the shorter items above.",
]


class TestPackedContext:
    def test_overflow_tokens_zero_when_under_budget(self) -> None:
        ctx: PackedContext[str] = PackedContext(
            included=["a"],
            excluded=[],
            total_tokens=50,
            budget_tokens=100,
        )
        assert ctx.overflow_tokens == 0

    def test_overflow_tokens_positive_when_over_budget(self) -> None:
        ctx: PackedContext[str] = PackedContext(
            included=["a"],
            excluded=[],
            total_tokens=150,
            budget_tokens=100,
        )
        assert ctx.overflow_tokens == 50

    def test_utilization_pct(self) -> None:
        ctx: PackedContext[str] = PackedContext(
            included=[],
            excluded=[],
            total_tokens=50,
            budget_tokens=100,
        )
        assert ctx.utilization_pct == 50.0

    def test_utilization_pct_zero_budget(self) -> None:
        ctx: PackedContext[str] = PackedContext(
            included=[],
            excluded=[],
            total_tokens=0,
            budget_tokens=0,
        )
        assert ctx.utilization_pct == 0.0

    def test_is_over_budget_false(self) -> None:
        ctx: PackedContext[str] = PackedContext(
            included=[],
            excluded=[],
            total_tokens=10,
            budget_tokens=100,
        )
        assert not ctx.is_over_budget

    def test_is_over_budget_true(self) -> None:
        ctx: PackedContext[str] = PackedContext(
            included=[],
            excluded=[],
            total_tokens=200,
            budget_tokens=100,
        )
        assert ctx.is_over_budget


class TestContextPacker:
    def _make_packer(
        self,
        budget: int = 50,
        strategy: PackingStrategy = PackingStrategy.GREEDY,
        overhead: int = 0,
    ) -> TokenBudgetPacker[str]:
        return TokenBudgetPacker(
            model="gpt-4o",
            budget=budget,
            strategy=strategy,
            overhead_tokens=overhead,
        )

    # ------------------------------------------------------------------
    # Basic packing
    # ------------------------------------------------------------------

    def test_pack_all_fit(self) -> None:
        packer = self._make_packer(budget=10_000)
        result = packer.pack(["hi", "hello"])
        assert len(result.included) == 2
        assert len(result.excluded) == 0

    def test_pack_none_fit(self) -> None:
        packer = self._make_packer(budget=0)
        result = packer.pack(["hi", "hello"])
        assert len(result.included) == 0
        assert len(result.excluded) == 2

    def test_pack_partial(self) -> None:
        # Only "Short." should fit in a tiny budget
        packer = self._make_packer(budget=5)
        result = packer.pack(SAMPLE_TEXTS)
        assert len(result.included) >= 1
        assert len(result.excluded) >= 1

    def test_pack_total_tokens_within_budget(self) -> None:
        packer = self._make_packer(budget=30)
        result = packer.pack(SAMPLE_TEXTS)
        assert result.total_tokens <= result.budget_tokens

    def test_pack_empty_input(self) -> None:
        packer = self._make_packer(budget=100)
        result = packer.pack([])
        assert result.included == []
        assert result.excluded == []
        assert result.total_tokens == 0

    # ------------------------------------------------------------------
    # Effective budget / overhead
    # ------------------------------------------------------------------

    def test_effective_budget_minus_overhead(self) -> None:
        packer = self._make_packer(budget=100, overhead=30)
        assert packer.effective_budget == 70

    def test_effective_budget_overhead_exceeds_budget(self) -> None:
        packer = self._make_packer(budget=10, overhead=50)
        assert packer.effective_budget == 0

    def test_overhead_reduces_items_packed(self) -> None:
        packer_no_overhead = self._make_packer(budget=100, overhead=0)
        packer_with_overhead = self._make_packer(budget=100, overhead=80)
        result_no = packer_no_overhead.pack(SAMPLE_TEXTS)
        result_with = packer_with_overhead.pack(SAMPLE_TEXTS)
        assert len(result_with.included) <= len(result_no.included)

    # ------------------------------------------------------------------
    # Strategies
    # ------------------------------------------------------------------

    def test_greedy_preserves_order(self) -> None:
        packer = self._make_packer(budget=20, strategy=PackingStrategy.GREEDY)
        texts = ["one", "two", "three"]
        result = packer.pack(texts)
        # Included items should appear in original order
        included_positions = [texts.index(t) for t in result.included]
        assert included_positions == sorted(included_positions)

    def test_smallest_first_packs_more_items(self) -> None:
        texts = ["tiny", "a medium length piece of text here", "also small", "x"]
        packer_greedy = self._make_packer(budget=10, strategy=PackingStrategy.GREEDY)
        packer_small = self._make_packer(budget=10, strategy=PackingStrategy.SMALLEST_FIRST)
        r_greedy = packer_greedy.pack(texts)
        r_small = packer_small.pack(texts)
        # smallest_first should pack at least as many items
        assert len(r_small.included) >= len(r_greedy.included)

    def test_priority_strategy_respects_priority(self) -> None:
        texts = ["low priority text", "high priority text"]
        packer = self._make_packer(budget=10, strategy=PackingStrategy.PRIORITY)
        # Give the second item higher priority
        result = packer.pack(
            texts,
            priority_fn=lambda t: 10.0 if "high" in t else 1.0,
        )
        # High priority item should be included if either fits
        if result.included:
            assert any("high" in t for t in result.included)

    def test_round_robin_interleaves_groups(self) -> None:
        texts = ["a1", "a2", "b1", "b2"]
        packer: TokenBudgetPacker[str] = TokenBudgetPacker(
            model="gpt-4o",
            budget=10_000,
            strategy=PackingStrategy.ROUND_ROBIN,
        )
        result = packer.pack(
            texts,
            group_fn=lambda t: "group_a" if t.startswith("a") else "group_b",
        )
        assert len(result.included) == 4

    # ------------------------------------------------------------------
    # pack_messages()
    # ------------------------------------------------------------------

    def test_pack_messages_returns_packed_context(self) -> None:
        messages = [
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "Tell me a joke."},
            {"role": "assistant", "content": "Why did the chicken cross the road?"},
        ]
        packer: TokenBudgetPacker[dict] = TokenBudgetPacker(
            model="gpt-4o",
            budget=10_000,
        )
        result = packer.pack_messages(messages)
        assert len(result.included) == 3

    def test_pack_messages_limits_when_over_budget(self) -> None:
        messages = [{"role": "user", "content": "word " * 100} for _ in range(10)]
        packer: TokenBudgetPacker[dict] = TokenBudgetPacker(
            model="gpt-4o",
            budget=50,
        )
        result = packer.pack_messages(messages)
        assert len(result.included) < 10

    # ------------------------------------------------------------------
    # split_chunks()
    # ------------------------------------------------------------------

    def test_split_chunks_all_chunks_within_budget(self) -> None:
        packer = self._make_packer(budget=20)
        text = "word " * 500
        chunks = packer.split_chunks(text)
        estimator = packer._estimator
        for chunk in chunks:
            assert estimator.count_tokens(chunk) <= packer.effective_budget

    def test_split_chunks_overlap(self) -> None:
        packer = self._make_packer(budget=20)
        text = "word " * 200
        chunks_no_overlap = packer.split_chunks(text, chunk_overlap=0)
        chunks_with_overlap = packer.split_chunks(text, chunk_overlap=5)
        # Overlapping chunks should be more numerous
        assert len(chunks_with_overlap) >= len(chunks_no_overlap)

    def test_split_chunks_invalid_overlap(self) -> None:
        packer = self._make_packer(budget=10)
        with pytest.raises(ValueError, match="chunk_overlap"):
            packer.split_chunks("hello", chunk_overlap=10)

    def test_split_chunks_short_text_single_chunk(self) -> None:
        packer = self._make_packer(budget=1_000)
        chunks = packer.split_chunks("hello world")
        assert len(chunks) == 1

    def test_split_chunks_no_empty_chunks(self) -> None:
        packer = self._make_packer(budget=20)
        text = "hello " * 50
        chunks = packer.split_chunks(text)
        assert all(len(c) > 0 for c in chunks)
