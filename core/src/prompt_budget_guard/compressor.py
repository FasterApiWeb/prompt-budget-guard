"""Prompt compression and Anthropic prompt-cache hint analysis.

:class:`PromptCompressor` reduces a prompt's token count through a cascade of
lossless and lossy transformations.  :meth:`get_cache_hints` analyses a prompt
for sections that are strong candidates for Anthropic's ``cache_control``
breakpoints (static, long-lived content ≥ 2 048 tokens) and returns typed
:class:`CacheHint` objects with position and token-count metadata.
"""

from __future__ import annotations

import copy
import logging
import re
import textwrap
from dataclasses import dataclass
from enum import Enum, StrEnum

from prompt_budget_guard.estimator import TokenEstimator

logger = logging.getLogger(__name__)

# Minimum token count for a section to be worth caching (Anthropic guideline)
_MIN_CACHE_TOKENS: int = 2_048

# Patterns that delimit "structural" sections of a prompt
_SECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^#{1,3}\s+.+$", re.MULTILINE),  # Markdown headings
    re.compile(r"^[-=]{4,}$", re.MULTILINE),  # Horizontal rules
    re.compile(
        r"<(system|context|document|tool|function|instructions?|examples?)[\s>]",
        re.IGNORECASE,
    ),  # XML-style section tags
    re.compile(r"^\s*\{\"[a-zA-Z_]+\"\s*:", re.MULTILINE),  # JSON block starts
]


class Strategy(Enum):
    """Compression strategy identifiers."""

    WHITESPACE = "whitespace"
    """Collapse runs of blank lines and trailing spaces (lossless)."""

    STRIP_COMMENTS = "strip_comments"
    """Remove ``#`` / ``//`` / ``/* … */`` code comments (near-lossless)."""

    SENTENCE_TRIM = "sentence_trim"
    """Drop trailing sentences until the text fits (lossy)."""

    ELLIPSIS_MIDDLE = "ellipsis_middle"
    """Keep the head and tail; elide the middle with a marker (lossy)."""

    TRUNCATE = "truncate"
    """Hard token-level truncation to the target (lossy, always fits)."""

    SUMMARIZE = "summarize"
    """LLM-based abstractive summarisation via the Anthropic API (lossy)."""


# ---------------------------------------------------------------------------
# CompressResult
# ---------------------------------------------------------------------------


@dataclass
class CompressResult:
    """The output of :meth:`PromptCompressor.compress`."""

    original_tokens: int
    """Token count of the input prompt."""

    compressed_tokens: int
    """Token count of :attr:`text`."""

    savings_pct: float
    """Percentage of tokens removed (0-100).  0.0 when no compression was
    applied."""

    text: str
    """The compressed prompt text (equal to the original if no compression was
    necessary)."""

    strategy: str
    """Name of the :class:`Strategy` that produced this result, or ``"none"``
    if no compression was necessary."""

    @property
    def tokens_saved(self) -> int:
        """Absolute number of tokens removed."""
        return max(0, self.original_tokens - self.compressed_tokens)


# ---------------------------------------------------------------------------
# CacheHint
# ---------------------------------------------------------------------------


@dataclass
class CacheHint:
    """A segment of a prompt that is a good candidate for an Anthropic
    ``cache_control`` breakpoint.

    Insert an Anthropic ``{"cache_control": {"type": "ephemeral"}}`` marker
    immediately after the segment identified by :attr:`text` (or use
    :attr:`end_char` to locate the insertion point in the original string).
    """

    text: str
    """The text of the cacheable segment, as it appears in the original prompt."""

    start_char: int
    """Character offset of the first character of :attr:`text` in the original
    prompt."""

    end_char: int
    """Character offset one past the last character of :attr:`text` (exclusive
    end, matching Python slice semantics)."""

    tokens: int
    """Token count of :attr:`text` according to the estimator's encoding."""


# ---------------------------------------------------------------------------
# PromptCompressor
# ---------------------------------------------------------------------------


class PromptCompressor:
    """Reduce prompt token counts and identify Anthropic prompt-cache breakpoints.

    A single :meth:`compress` call applies one or more :class:`Strategy`
    passes until the prompt fits within :attr:`target_tokens`.
    :meth:`get_cache_hints` analyses the prompt structure and returns the text
    segments that are the best candidates for ``cache_control`` breakpoints.

    Example::

        compressor = PromptCompressor(target_tokens=4_096)
        result = compressor.compress(long_system_prompt)
        print(f"Saved {result.savings_pct:.1f}% ({result.tokens_saved} tokens)")
        print(result.text[:200])

        hints = compressor.get_cache_hints(prompt)
        for hint in hints:
            print(f"Cache breakpoint at char {hint.end_char} ({hint.tokens} tokens)")
    """

    def __init__(
        self,
        *,
        target_tokens: int,
        model: str = "claude-sonnet-4-6",
        encoding: str = "cl100k_base",
        strategy: Strategy = Strategy.ELLIPSIS_MIDDLE,
        anthropic_api_key: str | None = None,
        summarize_model: str = "claude-haiku-4-5-20251001",
    ) -> None:
        """
        Args:
            target_tokens: Maximum token count the compressed prompt must fit
                within.
            model: LLM model name used only for context-window metadata.
            encoding: Tiktoken encoding name for token counting.
            strategy: Default compression strategy applied by :meth:`compress`
                when no *strategies* override is provided.
            anthropic_api_key: Required for :attr:`Strategy.SUMMARIZE`.
                Falls back to the ``ANTHROPIC_API_KEY`` environment variable.
            summarize_model: Claude model used for abstractive summarisation.
        """
        self.target_tokens = target_tokens
        self.model = model
        self.strategy = strategy
        self.anthropic_api_key = anthropic_api_key
        self.summarize_model = summarize_model
        self._est = TokenEstimator(model=model, encoding=encoding)

    def compress(
        self,
        prompt: str,
        *,
        strategies: list[Strategy] | None = None,
    ) -> CompressResult:
        """Compress *prompt* to fit within :attr:`target_tokens`.

        If *strategies* is given the list is applied in order until the prompt
        fits (cascading multi-pass).  If *strategies* is omitted the single
        :attr:`strategy` is applied.  When the prompt already fits it is
        returned unchanged with ``strategy="none"``.  If no strategy succeeds
        :attr:`Strategy.TRUNCATE` is applied as a guaranteed fallback.

        Args:
            prompt: The prompt text to compress.
            strategies: Ordered list of strategies to cascade.  The first
                strategy that produces a result within :attr:`target_tokens`
                wins.  If none succeeds, :attr:`Strategy.TRUNCATE` is used.

        Returns:
            :class:`CompressResult` with the compressed text and metrics.
        """
        original_tokens = self._est.count_tokens(prompt)

        if original_tokens <= self.target_tokens:
            return CompressResult(
                original_tokens=original_tokens,
                compressed_tokens=original_tokens,
                savings_pct=0.0,
                text=prompt,
                strategy="none",
            )

        pipeline = strategies if strategies is not None else [self.strategy]
        text = prompt
        used_strategy = self.strategy.value

        for strat in pipeline:
            text = self._apply(strat, text)
            used_strategy = strat.value
            if self._est.count_tokens(text) <= self.target_tokens:
                break
        else:
            # Guarantee we always fit by hard-truncating as a last resort
            text = self._apply(Strategy.TRUNCATE, text)
            used_strategy = Strategy.TRUNCATE.value

        compressed_tokens = self._est.count_tokens(text)
        savings_pct = (
            round((original_tokens - compressed_tokens) / original_tokens * 100, 2)
            if original_tokens > 0
            else 0.0
        )

        return CompressResult(
            original_tokens=original_tokens,
            compressed_tokens=compressed_tokens,
            savings_pct=savings_pct,
            text=text,
            strategy=used_strategy,
        )

    def get_cache_hints(self, prompt: str) -> list[CacheHint]:
        """Identify the best ``cache_control`` breakpoint candidates in *prompt*.

        Anthropic's prompt caching requires at least :data:`_MIN_CACHE_TOKENS`
        (~2 048) tokens before a breakpoint to be cost-effective.  This method
        splits the prompt at structural boundaries (Markdown headings, XML tags,
        JSON block starts, horizontal rules) and returns the segments whose
        accumulated token count meets the minimum threshold.

        Args:
            prompt: The full prompt text to analyse.

        Returns:
            List of :class:`CacheHint` objects in the order they appear in
            *prompt*.  Each hint identifies the cacheable text segment, its
            character offsets within *prompt*, and its token count.  An empty
            list means no segment meets the minimum token threshold.
        """
        split_points = self._find_split_points(prompt)

        if not split_points:
            token_count = self._est.count_tokens(prompt)
            if token_count >= _MIN_CACHE_TOKENS and not self._looks_dynamic(prompt):
                return [
                    CacheHint(
                        text=prompt,
                        start_char=0,
                        end_char=len(prompt),
                        tokens=token_count,
                    )
                ]
            return []

        boundaries = sorted({0} | set(split_points) | {len(prompt)})
        segments: list[tuple[int, int, str]] = []  # (start, end, text)
        for i in range(len(boundaries) - 1):
            start = boundaries[i]
            end = boundaries[i + 1]
            segments.append((start, end, prompt[start:end]))

        hints: list[CacheHint] = []
        acc_start = 0
        accumulated = ""
        accumulated_tokens = 0

        for seg_start, seg_end, seg_text in segments:
            seg_tokens = self._est.count_tokens(seg_text)
            if not accumulated:
                acc_start = seg_start
            accumulated += seg_text
            accumulated_tokens += seg_tokens

            if accumulated_tokens >= _MIN_CACHE_TOKENS:
                if not self._looks_dynamic(accumulated):
                    hints.append(
                        CacheHint(
                            text=accumulated,
                            start_char=acc_start,
                            end_char=seg_end,
                            tokens=accumulated_tokens,
                        )
                    )
                accumulated = ""
                accumulated_tokens = 0

        # Any remaining accumulated text that is large enough
        if accumulated_tokens >= _MIN_CACHE_TOKENS and not self._looks_dynamic(accumulated):
            last_end = segments[-1][1] if segments else len(prompt)
            hints.append(
                CacheHint(
                    text=accumulated,
                    start_char=acc_start,
                    end_char=last_end,
                    tokens=accumulated_tokens,
                )
            )

        return hints

    # ------------------------------------------------------------------
    # Strategy implementations
    # ------------------------------------------------------------------

    def _apply(self, strategy: Strategy, text: str) -> str:
        """Dispatch *text* to the appropriate compression method.

        Args:
            strategy: The strategy to apply.
            text: Input text.

        Returns:
            Compressed text.

        Raises:
            ValueError: If *strategy* is not a recognised :class:`Strategy` value.
        """
        dispatch = {
            Strategy.WHITESPACE: self._whitespace,
            Strategy.STRIP_COMMENTS: self._strip_comments,
            Strategy.SENTENCE_TRIM: self._sentence_trim,
            Strategy.ELLIPSIS_MIDDLE: self._ellipsis_middle,
            Strategy.TRUNCATE: self._truncate,
            Strategy.SUMMARIZE: self._summarize,
        }
        fn = dispatch.get(strategy)
        if fn is None:
            raise ValueError(f"Unknown strategy: {strategy!r}")
        return fn(text)

    def _whitespace(self, text: str) -> str:
        """Collapse redundant whitespace without altering meaningful content.

        Reduces runs of 3+ blank lines to a single blank line and strips
        trailing spaces from every line.

        Args:
            text: Input text.

        Returns:
            Whitespace-normalised text.
        """
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        lines = [line.rstrip() for line in text.splitlines()]
        return "\n".join(lines).strip()

    def _strip_comments(self, text: str) -> str:
        """Remove source-code comments from *text*.

        Handles Python ``#`` comments, C++ ``//`` comments, and C-style
        ``/* … */`` block comments.  Falls back to :meth:`_ellipsis_middle`
        if the result still exceeds :attr:`target_tokens`.

        Args:
            text: Input text (typically source code).

        Returns:
            Comment-stripped text.
        """
        text = re.sub(r"(?m)^\s*#.*$", "", text)
        text = re.sub(r"(?m)\s*//.*$", "", text)
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if self._est.count_tokens(text) > self.target_tokens:
            return self._ellipsis_middle(text)
        return text

    def _sentence_trim(self, text: str) -> str:
        """Drop trailing sentences until *text* fits within :attr:`target_tokens`.

        Splits on sentence-ending punctuation (``[.!?]``) followed by
        whitespace.  Falls back to :meth:`_truncate` if trimming exhausts all
        sentences.

        Args:
            text: Input text.

        Returns:
            Trimmed text.
        """
        sentence_re = re.compile(r"(?<=[.!?])\s+")
        sentences = sentence_re.split(text)
        while sentences:
            candidate = " ".join(sentences)
            if self._est.count_tokens(candidate) <= self.target_tokens:
                return candidate
            sentences.pop()
        return self._truncate(text)

    def _ellipsis_middle(self, text: str) -> str:
        """Keep the head and tail of *text*, eliding the middle with a marker.

        Allocates half the remaining budget to the head and half to the tail.
        Falls back to :meth:`_truncate` when the elision marker itself consumes
        the entire budget.

        Args:
            text: Input text.

        Returns:
            Text with the middle replaced by an elision notice.
        """
        marker = "\n\n[… content elided to fit token budget …]\n\n"
        marker_tokens = self._est.count_tokens(marker)
        available = self.target_tokens - marker_tokens
        if available <= 0:
            return self._truncate(text)

        enc = self._est._enc
        all_tokens = enc.encode(text)
        head_n = available // 2
        tail_n = available - head_n
        head = enc.decode(all_tokens[:head_n])
        tail = enc.decode(all_tokens[-tail_n:]) if tail_n > 0 else ""
        return head + marker + tail

    def _truncate(self, text: str) -> str:
        """Hard-truncate *text* to :attr:`target_tokens` at the token boundary.

        Args:
            text: Input text.

        Returns:
            Truncated text decoded back to a valid UTF-8 string.
        """
        enc = self._est._enc
        tokens = enc.encode(text)
        if len(tokens) <= self.target_tokens:
            return text
        return enc.decode(tokens[: self.target_tokens])

    def _summarize(self, text: str) -> str:
        """Use the Anthropic API to produce an abstractive summary of *text*.

        Requires the ``anthropic`` package and a valid API key (passed to the
        constructor or via the ``ANTHROPIC_API_KEY`` environment variable).

        Args:
            text: Input text to summarise.

        Returns:
            A concise summary targeting :attr:`target_tokens`.

        Raises:
            ImportError: If the ``anthropic`` package is not installed.
            anthropic.APIError: On API-level errors.
        """
        try:
            import anthropic
        except ImportError as exc:
            raise ImportError(
                "The 'anthropic' package is required for the SUMMARIZE strategy. "
                "Install it with: pip install anthropic"
            ) from exc

        import os

        api_key = self.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY")
        client = anthropic.Anthropic(api_key=api_key)

        response = client.messages.create(
            model=self.summarize_model,
            max_tokens=self.target_tokens,
            system=(
                "You are a context-compression assistant. "
                "Produce a concise summary of the following text that preserves all "
                "key facts, decisions, code details, and action items. "
                f"The summary must be under {self.target_tokens} tokens."
            ),
            messages=[
                {
                    "role": "user",
                    "content": textwrap.shorten(text, width=100_000, placeholder="…"),
                }
            ],
        )
        first = response.content[0]
        text_attr = getattr(first, "text", None)
        if isinstance(text_attr, str):
            return text_attr
        return str(first)

    # ------------------------------------------------------------------
    # Cache-hint helpers
    # ------------------------------------------------------------------

    def _find_split_points(self, prompt: str) -> set[int]:
        """Find character positions in *prompt* that mark structural boundaries.

        Scans for Markdown headings, horizontal rules, XML-style section tags,
        and JSON block starts.

        Args:
            prompt: The full prompt text.

        Returns:
            Set of integer character offsets indicating split positions.
        """
        points: set[int] = set()
        for pattern in _SECTION_PATTERNS:
            for m in pattern.finditer(prompt):
                points.add(m.start())
        return points

    @staticmethod
    def _looks_dynamic(text: str) -> bool:
        """Return ``True`` if *text* appears to contain template variables.

        Detects common placeholder patterns such as ``{{variable}}``,
        ``{variable}``, ``<VARIABLE>``, ``${variable}``, and ``%(variable)s``
        that suggest the text changes between requests and is not worth caching.

        Args:
            text: Text segment to inspect.

        Returns:
            Boolean indicating likely dynamism.
        """
        dynamic_patterns = [
            r"\{\{[^}]+\}\}",  # Jinja2 / Handlebars {{var}}
            r"\{[a-zA-Z_]\w*\}",  # Python f-string / .format() {var}
            r"<[A-Z_][A-Z_0-9]*>",  # Placeholder <VARIABLE>
            r"\$\{[^}]+\}",  # Shell / JS template ${var}
            r"%\([^)]+\)[sd]",  # %-style Python %(name)s
        ]
        return any(re.search(pat, text) for pat in dynamic_patterns)


# ---------------------------------------------------------------------------
# Legacy / alternate API (tests + MCP)
# ---------------------------------------------------------------------------


class CompressionStrategy(StrEnum):
    """String-valued strategies for :class:`ContextCompressor`."""

    TRUNCATE = "truncate"
    ELLIPSIS_MIDDLE = "ellipsis_middle"
    REMOVE_WHITESPACE = "remove_whitespace"
    STRIP_COMMENTS = "strip_comments"
    SENTENCE_TRIM = "sentence_trim"
    SUMMARIZE = "summarize"


def _compression_to_strategy(cs: CompressionStrategy) -> Strategy:
    if cs == CompressionStrategy.REMOVE_WHITESPACE:
        return Strategy.WHITESPACE
    return Strategy(cs.value)


@dataclass
class CompressionResult:
    """Compression outcome with both text and token fields (legacy shape)."""

    original_text: str
    compressed_text: str
    original_tokens: int
    compressed_tokens: int
    strategy: str

    @property
    def compression_ratio(self) -> float:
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
        return round(
            (self.original_tokens - self.compressed_tokens) / self.original_tokens * 100,
            2,
        )


class ContextCompressor:
    """Thin wrapper around :class:`PromptCompressor` using :class:`CompressionStrategy`."""

    def __init__(
        self,
        *,
        model: str = "gpt-4o",
        target_tokens: int,
        strategy: CompressionStrategy = CompressionStrategy.ELLIPSIS_MIDDLE,
        anthropic_api_key: str | None = None,
    ) -> None:
        self.model = model
        self.target_tokens = target_tokens
        self.strategy = strategy
        self._inner = PromptCompressor(
            target_tokens=target_tokens,
            model=model,
            strategy=_compression_to_strategy(strategy),
            anthropic_api_key=anthropic_api_key,
        )

    def compress(self, text: str) -> CompressionResult:
        strat = self.strategy
        if isinstance(strat, str):
            if strat not in {s.value for s in CompressionStrategy}:
                msg = f"Unknown strategy: {strat!r}"
                raise ValueError(msg)
            strat = CompressionStrategy(strat)
        elif not isinstance(strat, CompressionStrategy):
            msg = f"Unknown strategy: {strat!r}"
            raise ValueError(msg)
        inner_strat = _compression_to_strategy(strat)
        original_tokens = self._inner._est.count_tokens(text)
        if original_tokens <= self.target_tokens and inner_strat in (
            Strategy.WHITESPACE,
            Strategy.STRIP_COMMENTS,
        ):
            transformed = self._inner._apply(inner_strat, text)
            compressed_tokens = self._inner._est.count_tokens(transformed)
            return CompressionResult(
                original_text=text,
                compressed_text=transformed,
                original_tokens=original_tokens,
                compressed_tokens=compressed_tokens,
                strategy=inner_strat.value,
            )
        res = self._inner.compress(text, strategies=[inner_strat])
        return CompressionResult(
            original_text=text,
            compressed_text=res.text,
            original_tokens=res.original_tokens,
            compressed_tokens=res.compressed_tokens,
            strategy=res.strategy,
        )

    def compress_messages(
        self,
        messages: list[dict[str, str]],
        *,
        preserve_last_n: int = 0,
    ) -> list[dict[str, str]]:
        out = copy.deepcopy(messages)
        if not out:
            return out
        start = 1 if out[0].get("role") == "system" else 0
        end = len(out) - preserve_last_n
        for i in range(start, max(start, end)):
            content = str(out[i].get("content", ""))
            cr = self.compress(content)
            out[i]["content"] = cr.compressed_text
        return out

    def auto_compress(
        self,
        text: str,
        *,
        strategies: list[CompressionStrategy] | None = None,
    ) -> CompressionResult:
        pipeline = (
            [_compression_to_strategy(s) for s in strategies]
            if strategies
            else [_compression_to_strategy(self.strategy)]
        )
        res = self._inner.compress(text, strategies=pipeline)
        return CompressionResult(
            original_text=text,
            compressed_text=res.text,
            original_tokens=res.original_tokens,
            compressed_tokens=res.compressed_tokens,
            strategy=res.strategy,
        )
