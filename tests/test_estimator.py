"""Tests for prompt_budget_guard.estimator."""

from __future__ import annotations

import pytest

from prompt_budget_guard.estimator import (
    CONTEXT_LIMITS,
    EstimationResult,
    TokenEstimator,
)


class TestTokenEstimator:
    def setup_method(self) -> None:
        self.estimator = TokenEstimator(model="gpt-4o")

    # ------------------------------------------------------------------
    # estimate()
    # ------------------------------------------------------------------

    def test_estimate_returns_result(self) -> None:
        result = self.estimator.estimate("Hello, world!")
        assert isinstance(result, EstimationResult)
        assert result.token_count > 0

    def test_estimate_empty_string(self) -> None:
        result = self.estimator.estimate("")
        assert result.token_count == 0
        assert result.character_count == 0

    def test_estimate_character_count(self) -> None:
        text = "Hello"
        result = self.estimator.estimate(text)
        assert result.character_count == len(text)

    def test_estimate_model_field(self) -> None:
        result = self.estimator.estimate("test")
        assert result.model == "gpt-4o"

    def test_estimate_encoding_field(self) -> None:
        result = self.estimator.estimate("test")
        assert result.encoding_name in ("o200k_base", "cl100k_base")

    # ------------------------------------------------------------------
    # EstimationResult properties
    # ------------------------------------------------------------------

    def test_context_limit_known_model(self) -> None:
        result = self.estimator.estimate("test")
        assert result.context_limit == CONTEXT_LIMITS["gpt-4o"]

    def test_context_limit_unknown_model(self) -> None:
        est = TokenEstimator(model="unknown-model-xyz")
        result = est.estimate("test")
        assert result.context_limit is None

    def test_remaining_tokens(self) -> None:
        result = self.estimator.estimate("hello")
        limit = CONTEXT_LIMITS["gpt-4o"]
        assert result.remaining_tokens == limit - result.token_count

    def test_utilization_pct_small_text(self) -> None:
        result = self.estimator.estimate("hi")
        assert result.utilization_pct is not None
        assert 0.0 < result.utilization_pct < 1.0

    def test_tokens_per_char(self) -> None:
        result = self.estimator.estimate("Hello world")
        assert result.tokens_per_char > 0.0

    # ------------------------------------------------------------------
    # count_tokens()
    # ------------------------------------------------------------------

    def test_count_tokens_matches_estimate(self) -> None:
        text = "The quick brown fox jumps over the lazy dog."
        assert self.estimator.count_tokens(text) == self.estimator.estimate(text).token_count

    def test_count_tokens_increases_with_length(self) -> None:
        short = self.estimator.count_tokens("hi")
        long = self.estimator.count_tokens("hi " * 100)
        assert long > short

    # ------------------------------------------------------------------
    # estimate_messages()
    # ------------------------------------------------------------------

    def test_estimate_messages_basic(self) -> None:
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "What is 2 + 2?"},
        ]
        result = self.estimator.estimate_messages(messages)
        assert result.token_count > 0

    def test_estimate_messages_more_than_single_text(self) -> None:
        """Message estimation includes role overhead, so it should exceed raw text."""
        messages = [{"role": "user", "content": "Hello"}]
        raw = self.estimator.count_tokens("Hello")
        msg_result = self.estimator.estimate_messages(messages)
        assert msg_result.token_count > raw

    def test_estimate_messages_empty_list(self) -> None:
        result = self.estimator.estimate_messages([])
        # Only the reply-priming 3 tokens
        assert result.token_count == 3

    def test_estimate_messages_no_reply_priming(self) -> None:
        result_with = self.estimator.estimate_messages([{"role": "user", "content": "hi"}])
        result_without = self.estimator.estimate_messages(
            [{"role": "user", "content": "hi"}], include_reply_priming=False
        )
        assert result_with.token_count > result_without.token_count

    # ------------------------------------------------------------------
    # truncate_to_token_limit()
    # ------------------------------------------------------------------

    def test_truncate_short_text(self) -> None:
        text = "short"
        assert self.estimator.truncate_to_token_limit(text, 100) == text

    def test_truncate_long_text(self) -> None:
        text = "word " * 1000
        truncated = self.estimator.truncate_to_token_limit(text, 50)
        assert self.estimator.count_tokens(truncated) <= 50

    def test_truncate_returns_valid_string(self) -> None:
        text = "Hello " * 500
        result = self.estimator.truncate_to_token_limit(text, 10)
        assert isinstance(result, str)

    # ------------------------------------------------------------------
    # fits_in_context()
    # ------------------------------------------------------------------

    def test_fits_short_text(self) -> None:
        assert self.estimator.fits_in_context("hello")

    def test_fits_raises_for_unknown_model(self) -> None:
        est = TokenEstimator(model="my-custom-model")
        with pytest.raises(ValueError, match="Context limit not known"):
            est.fits_in_context("hello")

    def test_fits_respects_reserve(self) -> None:
        # Reserve almost the entire context – short text should still not fit
        limit = CONTEXT_LIMITS["gpt-4o"]
        assert not self.estimator.fits_in_context("hello", reserve_tokens=limit - 1)

    # ------------------------------------------------------------------
    # Model encoding fallback
    # ------------------------------------------------------------------

    def test_claude_model_falls_back_to_cl100k(self) -> None:
        est = TokenEstimator(model="claude-3-opus-20240229")
        result = est.estimate("test")
        assert result.token_count > 0

    def test_completely_unknown_model_uses_cl100k(self) -> None:
        est = TokenEstimator(model="totally-unknown-llm")
        result = est.estimate("test")
        assert result.token_count > 0

    # ------------------------------------------------------------------
    # Encoding cache
    # ------------------------------------------------------------------

    def test_encoding_cache_is_used(self) -> None:
        """Calling _load_encoding twice for the same model should return the same object."""
        enc1 = TokenEstimator._load_encoding("gpt-4o")
        enc2 = TokenEstimator._load_encoding("gpt-4o")
        assert enc1 is enc2
