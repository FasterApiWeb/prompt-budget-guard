"""Token estimation for various LLM models."""

from __future__ import annotations

import functools
from dataclasses import dataclass, field
from typing import Literal

import tiktoken

ModelFamily = Literal["gpt-4", "gpt-3.5-turbo", "claude", "o1", "o3"]

# Mapping of model name patterns to tiktoken encodings
_MODEL_ENCODING_MAP: dict[str, str] = {
    "gpt-4o": "o200k_base",
    "gpt-4": "cl100k_base",
    "gpt-3.5-turbo": "cl100k_base",
    "o1": "o200k_base",
    "o3": "o200k_base",
    "text-embedding-3": "cl100k_base",
    "text-davinci": "p50k_base",
    # Claude uses a cl100k-compatible tokenizer as an approximation
    "claude": "cl100k_base",
}

# Per-message overhead tokens (role + structural tokens)
_MESSAGE_OVERHEAD: dict[str, int] = {
    "gpt-4": 4,
    "gpt-3.5-turbo": 4,
    "gpt-4o": 3,
    "o1": 3,
    "claude": 3,
}

# Context window limits (in tokens)
CONTEXT_LIMITS: dict[str, int] = {
    "gpt-4o": 128_000,
    "gpt-4o-mini": 128_000,
    "gpt-4-turbo": 128_000,
    "gpt-4": 8_192,
    "gpt-3.5-turbo": 16_385,
    "o1": 200_000,
    "o1-mini": 128_000,
    "o3": 200_000,
    "claude-3-5-sonnet-20241022": 200_000,
    "claude-3-5-haiku-20241022": 200_000,
    "claude-3-opus-20240229": 200_000,
    "claude-sonnet-4-6": 200_000,
    "claude-opus-4-6": 200_000,
    "claude-haiku-4-5-20251001": 200_000,
}


@dataclass
class EstimationResult:
    """Result of a token estimation."""

    token_count: int
    model: str
    encoding_name: str
    character_count: int
    tokens_per_char: float = field(init=False)

    def __post_init__(self) -> None:
        self.tokens_per_char = (
            self.token_count / self.character_count if self.character_count > 0 else 0.0
        )

    @property
    def context_limit(self) -> int | None:
        """Return the context limit for the model, if known."""
        return CONTEXT_LIMITS.get(self.model)

    @property
    def remaining_tokens(self) -> int | None:
        """Tokens remaining before hitting the context limit."""
        limit = self.context_limit
        if limit is None:
            return None
        return max(0, limit - self.token_count)

    @property
    def utilization_pct(self) -> float | None:
        """Percentage of context window used (0–100)."""
        limit = self.context_limit
        if limit is None:
            return None
        return round(self.token_count / limit * 100, 2)


class TokenEstimator:
    """Estimates token counts for text and message lists.

    Uses tiktoken under the hood with model-appropriate encodings.
    Falls back to cl100k_base for unknown models.

    Example::

        estimator = TokenEstimator(model="gpt-4o")
        result = estimator.estimate("Hello, world!")
        print(result.token_count)
    """

    def __init__(self, model: str = "gpt-4o") -> None:
        self.model = model
        self._encoding = self._load_encoding(model)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def estimate(self, text: str) -> EstimationResult:
        """Estimate the number of tokens in *text*."""
        tokens = self._encoding.encode(text)
        return EstimationResult(
            token_count=len(tokens),
            model=self.model,
            encoding_name=self._encoding.name,
            character_count=len(text),
        )

    def estimate_messages(
        self,
        messages: list[dict[str, str]],
        *,
        include_reply_priming: bool = True,
    ) -> EstimationResult:
        """Estimate tokens for a chat-style message list.

        Args:
            messages: List of ``{"role": ..., "content": ...}`` dicts.
            include_reply_priming: Add 3 tokens to account for the
                assistant-turn preamble that OpenAI-style APIs prepend.

        Returns:
            :class:`EstimationResult` with the total token count.
        """
        overhead = self._per_message_overhead()
        total = 0
        all_text: list[str] = []

        for message in messages:
            total += overhead
            for key, value in message.items():
                tokens = self._encoding.encode(str(value))
                total += len(tokens)
                all_text.append(str(value))
            # role indicator costs one extra token
            total += 1

        if include_reply_priming:
            total += 3

        combined_text = " ".join(all_text)
        return EstimationResult(
            token_count=total,
            model=self.model,
            encoding_name=self._encoding.name,
            character_count=len(combined_text),
        )

    def count_tokens(self, text: str) -> int:
        """Convenience method – return raw token count for *text*."""
        return len(self._encoding.encode(text))

    def truncate_to_token_limit(self, text: str, max_tokens: int) -> str:
        """Truncate *text* so it fits within *max_tokens*.

        Decodes back to a string, so the result is always valid UTF-8.
        """
        tokens = self._encoding.encode(text)
        if len(tokens) <= max_tokens:
            return text
        return self._encoding.decode(tokens[:max_tokens])

    def fits_in_context(self, text: str, *, reserve_tokens: int = 0) -> bool:
        """Return True if *text* fits within the model's context window.

        Args:
            text: The text to check.
            reserve_tokens: Tokens to reserve for the completion/output.

        Raises:
            ValueError: If the model's context limit is not known.
        """
        limit = CONTEXT_LIMITS.get(self.model)
        if limit is None:
            raise ValueError(
                f"Context limit not known for model {self.model!r}. "
                "Use CONTEXT_LIMITS to register it."
            )
        count = self.count_tokens(text)
        return count + reserve_tokens <= limit

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _per_message_overhead(self) -> int:
        for prefix, overhead in _MESSAGE_OVERHEAD.items():
            if self.model.startswith(prefix):
                return overhead
        return 4  # conservative default

    @staticmethod
    @functools.lru_cache(maxsize=16)
    def _load_encoding(model: str) -> tiktoken.Encoding:
        """Load and cache a tiktoken encoding for *model*."""
        # Try exact model name first
        try:
            return tiktoken.encoding_for_model(model)
        except KeyError:
            pass

        # Fall back to prefix matching
        for prefix, enc_name in _MODEL_ENCODING_MAP.items():
            if model.startswith(prefix):
                return tiktoken.get_encoding(enc_name)

        # Ultimate fallback
        return tiktoken.get_encoding("cl100k_base")
