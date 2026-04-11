"""Tests for prompt_budget_guard.compressor."""

from __future__ import annotations

import pytest

from prompt_budget_guard.compressor import (
    CompressionResult,
    CompressionStrategy,
    ContextCompressor,
)
from prompt_budget_guard.estimator import TokenEstimator

LONG_TEXT = " ".join(["This is a sentence with several words in it."] * 200)
SHORT_TEXT = "Hello, world!"


@pytest.fixture()
def estimator() -> TokenEstimator:
    return TokenEstimator(model="gpt-4o")


def make_compressor(target: int, strategy: CompressionStrategy) -> ContextCompressor:
    return ContextCompressor(model="gpt-4o", target_tokens=target, strategy=strategy)


class TestCompressionResult:
    def test_compression_ratio_full(self) -> None:
        result = CompressionResult(
            original_text="abc",
            compressed_text="abc",
            original_tokens=10,
            compressed_tokens=10,
            strategy="none",
        )
        assert result.compression_ratio == pytest.approx(1.0)

    def test_compression_ratio_half(self) -> None:
        result = CompressionResult(
            original_text="abc",
            compressed_text="a",
            original_tokens=10,
            compressed_tokens=5,
            strategy="truncate",
        )
        assert result.compression_ratio == pytest.approx(0.5)

    def test_tokens_saved(self) -> None:
        result = CompressionResult(
            original_text="abc",
            compressed_text="a",
            original_tokens=100,
            compressed_tokens=40,
            strategy="truncate",
        )
        assert result.tokens_saved == 60

    def test_savings_pct(self) -> None:
        result = CompressionResult(
            original_text="abc",
            compressed_text="a",
            original_tokens=100,
            compressed_tokens=25,
            strategy="truncate",
        )
        assert result.savings_pct == pytest.approx(75.0)

    def test_savings_pct_zero_original(self) -> None:
        result = CompressionResult(
            original_text="",
            compressed_text="",
            original_tokens=0,
            compressed_tokens=0,
            strategy="none",
        )
        assert result.savings_pct == 0.0


class TestContextCompressor:
    # ------------------------------------------------------------------
    # No-op when text fits
    # ------------------------------------------------------------------

    def test_no_compression_when_fits(self, estimator: TokenEstimator) -> None:
        token_count = estimator.count_tokens(SHORT_TEXT)
        compressor = make_compressor(token_count + 100, CompressionStrategy.TRUNCATE)
        result = compressor.compress(SHORT_TEXT)
        assert result.compressed_text == SHORT_TEXT
        assert result.strategy == "none"

    def test_no_compression_result_has_equal_tokens(self, estimator: TokenEstimator) -> None:
        token_count = estimator.count_tokens(SHORT_TEXT)
        compressor = make_compressor(token_count + 100, CompressionStrategy.TRUNCATE)
        result = compressor.compress(SHORT_TEXT)
        assert result.original_tokens == result.compressed_tokens

    # ------------------------------------------------------------------
    # TRUNCATE
    # ------------------------------------------------------------------

    def test_truncate_fits_in_target(self, estimator: TokenEstimator) -> None:
        target = 20
        compressor = make_compressor(target, CompressionStrategy.TRUNCATE)
        result = compressor.compress(LONG_TEXT)
        assert estimator.count_tokens(result.compressed_text) <= target

    def test_truncate_result_is_string(self) -> None:
        compressor = make_compressor(10, CompressionStrategy.TRUNCATE)
        result = compressor.compress(LONG_TEXT)
        assert isinstance(result.compressed_text, str)

    def test_truncate_strategy_field(self) -> None:
        compressor = make_compressor(10, CompressionStrategy.TRUNCATE)
        result = compressor.compress(LONG_TEXT)
        assert result.strategy == "truncate"

    # ------------------------------------------------------------------
    # ELLIPSIS_MIDDLE
    # ------------------------------------------------------------------

    def test_ellipsis_middle_fits_in_target(self, estimator: TokenEstimator) -> None:
        target = 50
        compressor = make_compressor(target, CompressionStrategy.ELLIPSIS_MIDDLE)
        result = compressor.compress(LONG_TEXT)
        assert estimator.count_tokens(result.compressed_text) <= target + 5  # small margin

    def test_ellipsis_middle_contains_elision_marker(self) -> None:
        target = 50
        compressor = make_compressor(target, CompressionStrategy.ELLIPSIS_MIDDLE)
        result = compressor.compress(LONG_TEXT)
        assert "elided" in result.compressed_text

    def test_ellipsis_middle_preserves_start(self) -> None:
        text = "STARTMARKER " + ("filler " * 500) + "ENDMARKER"
        compressor = make_compressor(30, CompressionStrategy.ELLIPSIS_MIDDLE)
        result = compressor.compress(text)
        assert "STARTMARKER" in result.compressed_text

    def test_ellipsis_middle_preserves_end(self) -> None:
        text = "STARTMARKER " + ("filler " * 500) + " ENDMARKER"
        compressor = make_compressor(30, CompressionStrategy.ELLIPSIS_MIDDLE)
        result = compressor.compress(text)
        assert "ENDMARKER" in result.compressed_text

    # ------------------------------------------------------------------
    # REMOVE_WHITESPACE
    # ------------------------------------------------------------------

    def test_remove_whitespace_reduces_tokens(self, estimator: TokenEstimator) -> None:
        padded = "word   " * 200 + "\n\n\n\n" * 50
        compressor = make_compressor(10_000, CompressionStrategy.REMOVE_WHITESPACE)
        result = compressor.compress(padded)
        assert result.compressed_tokens <= result.original_tokens

    def test_remove_whitespace_no_triple_newlines(self) -> None:
        text = "line1\n\n\n\n\nline2"
        compressor = make_compressor(10_000, CompressionStrategy.REMOVE_WHITESPACE)
        result = compressor.compress(text)
        assert "\n\n\n" not in result.compressed_text

    # ------------------------------------------------------------------
    # STRIP_COMMENTS
    # ------------------------------------------------------------------

    def test_strip_comments_removes_python_comments(self) -> None:
        code = "\n".join(
            [
                "# This is a comment",
                "x = 1  # inline comment",
                "def foo():",
                "    # body comment",
                "    return x",
            ]
            * 100
        )
        compressor = make_compressor(10_000, CompressionStrategy.STRIP_COMMENTS)
        result = compressor.compress(code)
        # Standalone comment lines should be gone
        lines = [
            line for line in result.compressed_text.splitlines() if line.strip().startswith("#")
        ]
        assert len(lines) == 0

    def test_strip_comments_removes_cpp_comments(self) -> None:
        code = "\n".join(["int x = 1; // init x", "// another comment"] * 100)
        compressor = make_compressor(10_000, CompressionStrategy.STRIP_COMMENTS)
        result = compressor.compress(code)
        assert "// init x" not in result.compressed_text

    # ------------------------------------------------------------------
    # SENTENCE_TRIM
    # ------------------------------------------------------------------

    def test_sentence_trim_fits_in_target(self, estimator: TokenEstimator) -> None:
        target = 30
        text = " ".join(["Short sentence here."] * 50)
        compressor = make_compressor(target, CompressionStrategy.SENTENCE_TRIM)
        result = compressor.compress(text)
        assert estimator.count_tokens(result.compressed_text) <= target + 5

    def test_sentence_trim_result_non_empty(self) -> None:
        text = "One sentence. Two sentence. Three sentence. " * 100
        compressor = make_compressor(20, CompressionStrategy.SENTENCE_TRIM)
        result = compressor.compress(text)
        assert len(result.compressed_text) > 0

    # ------------------------------------------------------------------
    # compress_messages()
    # ------------------------------------------------------------------

    def test_compress_messages_preserves_system(self) -> None:
        messages = [
            {"role": "system", "content": "You are helpful. " * 500},
            {"role": "user", "content": "Hello " * 500},
        ]
        compressor = make_compressor(10, CompressionStrategy.TRUNCATE)
        result = compressor.compress_messages(messages)
        # System message should be untouched
        assert result[0]["content"] == messages[0]["content"]

    def test_compress_messages_preserves_last_n(self) -> None:
        messages = [
            {"role": "user", "content": "word " * 200},
            {"role": "assistant", "content": "word " * 200},
            {"role": "user", "content": "Final question word " * 200},
        ]
        compressor = make_compressor(10, CompressionStrategy.TRUNCATE)
        result = compressor.compress_messages(messages, preserve_last_n=1)
        # Last message should not be compressed
        assert result[-1]["content"] == messages[-1]["content"]

    def test_compress_messages_empty_input(self) -> None:
        compressor = make_compressor(100, CompressionStrategy.TRUNCATE)
        assert compressor.compress_messages([]) == []

    def test_compress_messages_compresses_middle(self, estimator: TokenEstimator) -> None:
        long_content = "word " * 200
        messages = [
            {"role": "user", "content": long_content},
            {"role": "assistant", "content": "ok"},
        ]
        target = 10
        compressor = make_compressor(target, CompressionStrategy.TRUNCATE)
        result = compressor.compress_messages(messages, preserve_last_n=1)
        compressed_tokens = estimator.count_tokens(result[0]["content"])
        assert compressed_tokens <= target

    # ------------------------------------------------------------------
    # auto_compress()
    # ------------------------------------------------------------------

    def test_auto_compress_fits_in_target(self, estimator: TokenEstimator) -> None:
        target = 50
        compressor = make_compressor(target, CompressionStrategy.TRUNCATE)
        result = compressor.auto_compress(LONG_TEXT)
        assert estimator.count_tokens(result.compressed_text) <= target + 5

    def test_auto_compress_no_compression_needed(self) -> None:
        compressor = make_compressor(10_000, CompressionStrategy.TRUNCATE)
        result = compressor.auto_compress(SHORT_TEXT)
        assert result.compressed_text == SHORT_TEXT

    def test_auto_compress_custom_strategy_order(self, estimator: TokenEstimator) -> None:
        target = 40
        compressor = make_compressor(target, CompressionStrategy.TRUNCATE)
        result = compressor.auto_compress(
            LONG_TEXT,
            strategies=[CompressionStrategy.TRUNCATE],
        )
        assert estimator.count_tokens(result.compressed_text) <= target

    # ------------------------------------------------------------------
    # Invalid strategy
    # ------------------------------------------------------------------

    def test_invalid_strategy_raises(self) -> None:
        compressor = ContextCompressor(
            model="gpt-4o",
            target_tokens=10,
            strategy=CompressionStrategy.SUMMARIZE,  # Valid enum, but requires API key
        )
        # Monkeypatch strategy to an invalid value to test error path
        compressor.strategy = "not_a_strategy"  # type: ignore[assignment]
        with pytest.raises(ValueError, match="Unknown strategy"):
            compressor.compress(LONG_TEXT)
