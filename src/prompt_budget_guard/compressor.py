"""Context compression strategies for reducing token counts."""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from prompt_budget_guard.estimator import TokenEstimator


class CompressionStrategy(Enum):
    """Available compression strategies."""

    TRUNCATE = "truncate"
    """Hard-truncate to the token limit (fastest, lossy)."""

    ELLIPSIS_MIDDLE = "ellipsis_middle"
    """Keep the start and end of the text, elide the middle."""

    REMOVE_WHITESPACE = "remove_whitespace"
    """Collapse excess whitespace and blank lines."""

    STRIP_COMMENTS = "strip_comments"
    """Remove code comments (# and //-style)."""

    SUMMARIZE = "summarize"
    """Use an LLM to produce a condensed summary (requires Anthropic API key)."""

    SENTENCE_TRIM = "sentence_trim"
    """Remove trailing sentences until the text fits the budget."""


@dataclass
class CompressionResult:
    """The result of a compression operation."""

    original_text: str
    compressed_text: str
    original_tokens: int
    compressed_tokens: int
    strategy: str

    @property
    def compression_ratio(self) -> float:
        """Ratio of compressed to original token count (lower = more compressed)."""
        if self.original_tokens == 0:
            return 1.0
        return self.compressed_tokens / self.original_tokens

    @property
    def tokens_saved(self) -> int:
        return max(0, self.original_tokens - self.compressed_tokens)

    @property
    def savings_pct(self) -> float:
        if self.original_tokens == 0:
            return 0.0
        return round(self.tokens_saved / self.original_tokens * 100, 2)


class ContextCompressor:
    """Compress text or message context to fit within a token budget.

    Supports multiple strategies ranging from lossless whitespace removal
    to lossy truncation and LLM-based summarisation.

    Example::

        compressor = ContextCompressor(model="gpt-4o", target_tokens=2048)
        result = compressor.compress(long_text)
        print(result.savings_pct, "% saved")
    """

    def __init__(
        self,
        *,
        model: str = "gpt-4o",
        target_tokens: int,
        strategy: CompressionStrategy = CompressionStrategy.ELLIPSIS_MIDDLE,
        anthropic_api_key: str | None = None,
        summarize_model: str = "claude-haiku-4-5-20251001",
    ) -> None:
        """
        Args:
            model: Tokeniser model used for counting.
            target_tokens: The maximum token count after compression.
            strategy: Which compression algorithm to apply.
            anthropic_api_key: Required when using ``SUMMARIZE`` strategy.
            summarize_model: Claude model to use for summarisation.
        """
        self.model = model
        self.target_tokens = target_tokens
        self.strategy = strategy
        self.anthropic_api_key = anthropic_api_key
        self.summarize_model = summarize_model
        self._estimator = TokenEstimator(model=model)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def compress(self, text: str) -> CompressionResult:
        """Compress *text* using the configured strategy.

        If *text* already fits within ``target_tokens``, it is returned
        unchanged with no compression applied.
        """
        original_tokens = self._estimator.count_tokens(text)

        if original_tokens <= self.target_tokens:
            return CompressionResult(
                original_text=text,
                compressed_text=text,
                original_tokens=original_tokens,
                compressed_tokens=original_tokens,
                strategy="none",
            )

        strategy_fn: dict[CompressionStrategy, Callable[[], str]] = {
            CompressionStrategy.TRUNCATE: lambda: self._truncate(text),
            CompressionStrategy.ELLIPSIS_MIDDLE: lambda: self._ellipsis_middle(text),
            CompressionStrategy.REMOVE_WHITESPACE: lambda: self._remove_whitespace(text),
            CompressionStrategy.STRIP_COMMENTS: lambda: self._strip_comments(text),
            CompressionStrategy.SUMMARIZE: lambda: self._summarize(text),
            CompressionStrategy.SENTENCE_TRIM: lambda: self._sentence_trim(text),
        }

        fn = strategy_fn.get(self.strategy)
        if fn is None:
            raise ValueError(f"Unknown strategy: {self.strategy!r}")

        compressed = fn()
        compressed_tokens = self._estimator.count_tokens(compressed)

        return CompressionResult(
            original_text=text,
            compressed_text=compressed,
            original_tokens=original_tokens,
            compressed_tokens=compressed_tokens,
            strategy=self.strategy.value,
        )

    def compress_messages(
        self,
        messages: list[dict[str, str]],
        *,
        preserve_last_n: int = 1,
    ) -> list[dict[str, str]]:
        """Compress a list of chat messages to fit within the target budget.

        System messages and the last ``preserve_last_n`` user/assistant turns
        are never compressed.

        Args:
            messages: List of ``{"role": ..., "content": ...}`` dicts.
            preserve_last_n: How many trailing messages to leave untouched.

        Returns:
            A new message list with eligible messages compressed.
        """
        if not messages:
            return messages

        protected = set(range(len(messages) - preserve_last_n, len(messages)))
        result: list[dict[str, str]] = []

        for idx, msg in enumerate(messages):
            if idx in protected or msg.get("role") == "system":
                result.append(msg)
                continue

            content = msg.get("content", "")
            token_count = self._estimator.count_tokens(content)
            if token_count > self.target_tokens:
                compressed = self.compress(content)
                result.append({**msg, "content": compressed.compressed_text})
            else:
                result.append(msg)

        return result

    def auto_compress(
        self,
        text: str,
        *,
        strategies: list[CompressionStrategy] | None = None,
    ) -> CompressionResult:
        """Try strategies in order until *text* fits within *target_tokens*.

        Args:
            text: The text to compress.
            strategies: Ordered list of strategies to try. Defaults to
                ``[REMOVE_WHITESPACE, ELLIPSIS_MIDDLE, TRUNCATE]``.

        Returns:
            The first :class:`CompressionResult` that fits, or the result of
            the last strategy if none fully succeeds.
        """
        if strategies is None:
            strategies = [
                CompressionStrategy.REMOVE_WHITESPACE,
                CompressionStrategy.SENTENCE_TRIM,
                CompressionStrategy.ELLIPSIS_MIDDLE,
                CompressionStrategy.TRUNCATE,
            ]

        result: CompressionResult | None = None
        for strategy in strategies:
            compressor = ContextCompressor(
                model=self.model,
                target_tokens=self.target_tokens,
                strategy=strategy,
                anthropic_api_key=self.anthropic_api_key,
                summarize_model=self.summarize_model,
            )
            result = compressor.compress(text)
            if result.compressed_tokens <= self.target_tokens:
                return result
            text = result.compressed_text  # carry forward for next pass

        assert result is not None
        return result

    # ------------------------------------------------------------------
    # Strategy implementations
    # ------------------------------------------------------------------

    def _truncate(self, text: str) -> str:
        return self._estimator.truncate_to_token_limit(text, self.target_tokens)

    def _ellipsis_middle(self, text: str) -> str:
        ellipsis = "\n\n[... content elided to fit token budget ...]\n\n"
        ellipsis_tokens = self._estimator.count_tokens(ellipsis)
        available = self.target_tokens - ellipsis_tokens
        if available <= 0:
            return self._truncate(text)

        enc = self._estimator._encoding
        all_tokens = enc.encode(text)
        head_count = available // 2
        tail_count = available - head_count

        head = enc.decode(all_tokens[:head_count])
        tail = enc.decode(all_tokens[-tail_count:]) if tail_count > 0 else ""
        return head + ellipsis + tail

    def _remove_whitespace(self, text: str) -> str:
        # Collapse runs of blank lines to a single blank line
        text = re.sub(r"\n{3,}", "\n\n", text)
        # Collapse runs of spaces/tabs within lines
        text = re.sub(r"[ \t]{2,}", " ", text)
        # Trim trailing whitespace on each line
        lines = [line.rstrip() for line in text.splitlines()]
        text = "\n".join(lines).strip()
        # If still over budget, fall back to ellipsis
        if self._estimator.count_tokens(text) > self.target_tokens:
            return ContextCompressor(
                model=self.model,
                target_tokens=self.target_tokens,
                strategy=CompressionStrategy.ELLIPSIS_MIDDLE,
            )._ellipsis_middle(text)
        return text

    def _strip_comments(self, text: str) -> str:
        # Remove Python-style # comments (not inside strings – best-effort)
        text = re.sub(r"(?m)^\s*#.*$", "", text)
        # Remove C++-style // comments
        text = re.sub(r"(?m)\s*//.*$", "", text)
        # Remove /* ... */ block comments
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if self._estimator.count_tokens(text) > self.target_tokens:
            return self._ellipsis_middle(text)
        return text

    def _sentence_trim(self, text: str) -> str:
        """Remove sentences from the end until the text fits."""
        # Split on sentence-ending punctuation
        sentence_end = re.compile(r"(?<=[.!?])\s+")
        sentences = sentence_end.split(text)
        while sentences:
            candidate = " ".join(sentences)
            if self._estimator.count_tokens(candidate) <= self.target_tokens:
                return candidate
            sentences.pop()
        return self._truncate(text)

    def _summarize(self, text: str) -> str:
        """Use the Anthropic API to produce a concise summary."""
        try:
            import anthropic
        except ImportError as exc:
            raise ImportError(
                "anthropic package is required for SUMMARIZE strategy. "
                "Install it with: pip install anthropic"
            ) from exc

        client = anthropic.Anthropic(
            api_key=self.anthropic_api_key,
        )

        system = (
            "You are a context compression assistant. "
            "Produce a concise summary of the following text that preserves "
            "all key facts, decisions, and action items. "
            f"The summary must be under {self.target_tokens} tokens."
        )

        response = client.messages.create(
            model=self.summarize_model,
            max_tokens=self.target_tokens,
            system=system,
            messages=[{"role": "user", "content": textwrap.shorten(text, width=50_000)}],
        )
        return response.content[0].text
