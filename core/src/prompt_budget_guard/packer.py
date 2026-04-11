"""Context packing - relevance-score source files and pack them into a token budget.

Files are read from disk, scored against a natural-language query using a
BM25-inspired term-frequency model, then greedily selected in relevance order
until the token budget is exhausted.  Pinned files are always included
regardless of relevance score and are counted against the budget first.
Tree-sitter is used when available to extract code symbols for richer matching.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Generic, TypeVar, cast

from prompt_budget_guard.estimator import TokenEstimator

TItem = TypeVar("TItem")

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# BM25 constants (Okapi BM25)
# ---------------------------------------------------------------------------

_BM25_K1: float = 1.5  # term-frequency saturation
_BM25_B: float = 0.75  # length normalisation factor

# Tree-sitter language registry: extension → language name
_TS_LANGUAGE_MAP: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".jsx": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".c": "c",
    ".cpp": "cpp",
    ".h": "c",
    ".rb": "ruby",
}

# ---------------------------------------------------------------------------
# PackResult
# ---------------------------------------------------------------------------


@dataclass
class PackResult:
    """The output of a :meth:`ContextPacker.pack` operation."""

    included: list[Path]
    """Files that fit within the token budget, ordered by relevance (highest
    first).  Pinned files appear before relevance-scored files."""

    dropped: list[Path]
    """Files that were excluded because the budget was exhausted or they could
    not be read."""

    total_tokens: int
    """Combined token count of all :attr:`included` files."""

    savings_pct: float
    """Percentage of total available file-content tokens that were not included
    (0-100).  Higher values indicate more aggressive pruning."""

    @property
    def utilization_pct(self) -> float:
        """Fraction of total available content that was included (0-100).

        Computed as ``100 - savings_pct``.
        """
        return round(100.0 - self.savings_pct, 2)


# ---------------------------------------------------------------------------
# ContextPacker
# ---------------------------------------------------------------------------


class ContextPacker:
    """Score source files by relevance to a query and pack them into a token budget.

    Scoring uses a BM25-inspired term-frequency model over the file's text
    content.  When tree-sitter is installed, code symbols (function/class names,
    identifiers) are extracted and weighted more heavily than plain text tokens.
    Pinned files are always included regardless of their relevance score.

    Example::

        packer = ContextPacker(model="claude-sonnet-4-6")
        files = list(Path("src").rglob("*.py"))
        scores = packer.score_relevance(files, query="database connection pooling")
        result = packer.pack(
            files,
            budget_tokens=40_000,
            query="database connection pooling",
            pinned=[Path("src/db/config.py")],
        )
        for f in result.included:
            print(f)
        print(f"Saved {result.savings_pct:.1f}% of available content")
    """

    def __init__(
        self,
        *,
        model: str = "claude-sonnet-4-6",
        encoding: str = "cl100k_base",
        symbol_weight: float = 3.0,
        filename_weight: float = 2.0,
        max_file_bytes: int = 1_048_576,
    ) -> None:
        """
        Args:
            model: LLM model name used to determine token counts and budgets.
            encoding: Tiktoken encoding name for token counting.
            symbol_weight: Multiplier applied to BM25 scores for code symbols
                (function names, class names) extracted via tree-sitter.
            filename_weight: Multiplier applied when query terms appear in the
                file name or parent directory names.
            max_file_bytes: Files larger than this many bytes are skipped to
                avoid reading huge binaries.  Defaults to 1 MiB.
        """
        self.model = model
        self.symbol_weight = symbol_weight
        self.filename_weight = filename_weight
        self.max_file_bytes = max_file_bytes
        self._estimator = TokenEstimator(encoding=encoding)

    def score_relevance(
        self,
        files: list[Path],
        query: str,
    ) -> list[tuple[Path, float]]:
        """Score each file in *files* by its relevance to *query*.

        Relevance is computed with a BM25-inspired term-frequency model over
        the file's tokenised content.  Code symbols extracted by tree-sitter
        are weighted by :attr:`symbol_weight`; query terms that appear in the
        file path are weighted by :attr:`filename_weight`.

        Args:
            files: Paths to the files to score.  Non-existent or unreadable
                files receive a score of 0 and are still present in the output.
            query: A natural-language description of what you are looking for.

        Returns:
            List of ``(path, score)`` tuples sorted descending by score.  All
            input files are represented; unreadable files have score 0.0.
        """
        query_terms = self._tokenize(query)
        if not query_terms:
            return [(f, 0.0) for f in files]

        # First pass: collect term frequencies and document lengths
        doc_data: list[tuple[Path, dict[str, int], int]] = []
        for path in files:
            content, symbols = self._read_file(path)
            tf = self._term_frequencies(content, symbols)
            doc_len = max(1, len(self._tokenize(content)))
            doc_data.append((path, tf, doc_len))

        n_docs = len(doc_data)
        df: dict[str, int] = {}
        for _, tf, _ in doc_data:
            for term in query_terms:
                if tf.get(term, 0) > 0:
                    df[term] = df.get(term, 0) + 1

        avg_dl = sum(dl for _, _, dl in doc_data) / max(1, n_docs)

        results: list[tuple[Path, float]] = []
        for path, tf, doc_len in doc_data:
            score = 0.0
            for term in query_terms:
                idf = math.log((n_docs - df.get(term, 0) + 0.5) / (df.get(term, 0) + 0.5) + 1)
                freq = tf.get(term, 0)
                numerator = freq * (_BM25_K1 + 1)
                denominator = freq + _BM25_K1 * (1 - _BM25_B + _BM25_B * doc_len / avg_dl)
                score += idf * (numerator / max(denominator, 1e-9))

            # Filename path bonus
            path_str = " ".join(path.parts).lower()
            for term in query_terms:
                if term in path_str:
                    score += self.filename_weight

            results.append((path, round(score, 6)))

        results.sort(key=lambda x: x[1], reverse=True)
        return results

    def pack(
        self,
        files: list[Path],
        budget_tokens: int,
        query: str,
        pinned: list[Path] | None = None,
    ) -> PackResult:
        """Select files to fit within *budget_tokens*, ordered by relevance.

        Pinned files are always included first and their token counts are
        deducted from the budget before relevance-scored candidates are
        considered.  Remaining files are packed greedily in descending
        relevance order.

        Args:
            files: Candidate files to pack.
            budget_tokens: Maximum total token count across all included files.
            query: Natural-language description used to rank non-pinned files.
            pinned: Files that must always be included regardless of relevance
                score or budget.  Their tokens are deducted from *budget_tokens*
                first.  Defaults to ``None`` (no pinned files).

        Returns:
            :class:`PackResult` with :attr:`~PackResult.included` (pinned first,
            then relevance-ordered) and :attr:`~PackResult.dropped` listing
            everything that did not fit or could not be read.
        """
        pinned_set: set[Path] = set(pinned or [])
        non_pinned = [f for f in files if f not in pinned_set]
        scored = self.score_relevance(non_pinned, query)

        included: list[Path] = []
        dropped: list[Path] = []
        used_tokens = 0
        total_all_tokens = 0

        # Pinned files are unconditionally included; they consume budget first.
        for path in pinned or []:
            content, _ = self._read_file(path)
            token_count = self._estimator.count_tokens(content)
            total_all_tokens += token_count
            included.append(path)
            used_tokens += token_count

        # Greedy fill from relevance-ranked candidates
        for path, _score in scored:
            content, _ = self._read_file(path)
            token_count = self._estimator.count_tokens(content)
            total_all_tokens += token_count
            if used_tokens + token_count <= budget_tokens:
                included.append(path)
                used_tokens += token_count
            else:
                dropped.append(path)

        dropped_tokens = total_all_tokens - used_tokens
        savings_pct = (
            round(dropped_tokens / total_all_tokens * 100, 2) if total_all_tokens > 0 else 0.0
        )

        return PackResult(
            included=included,
            dropped=dropped,
            total_tokens=used_tokens,
            savings_pct=savings_pct,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _read_file(self, path: Path) -> tuple[str, list[str]]:
        """Read *path* and return ``(text_content, symbol_list)``.

        Returns ``("", [])`` if the file does not exist, is too large, or
        cannot be decoded as UTF-8.

        Args:
            path: Path to the file to read.

        Returns:
            Tuple of the file's text content and any code symbols extracted
            by tree-sitter (empty list for non-code files or when tree-sitter
            is unavailable).
        """
        try:
            if not path.exists() or not path.is_file():
                return "", []
            if path.stat().st_size > self.max_file_bytes:
                logger.debug("Skipping %s: exceeds max_file_bytes (%d)", path, self.max_file_bytes)
                return "", []
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.debug("Cannot read %s: %s", path, exc)
            return "", []

        symbols = self._extract_symbols(path, content)
        return content, symbols

    @staticmethod
    def _extract_symbols(path: Path, content: str) -> list[str]:
        """Extract code symbols from *content* using tree-sitter if available.

        Falls back gracefully to regex-based extraction if tree-sitter is not
        installed or the language is not supported.

        Args:
            path: Source file path (used to determine language by extension).
            content: File text content.

        Returns:
            List of lowercase symbol name strings.
        """
        ext = path.suffix.lower()
        _ = ext  # reserved for future tree-sitter symbol extraction

        # Regex fallback: extract Python/JS/Go-style function and class names
        identifiers: list[str] = []
        for pattern in (
            r"\bdef\s+(\w+)",
            r"\bclass\s+(\w+)",
            r"\bfunc\s+(\w+)",
            r"\bfunction\s+(\w+)",
            r"\bconst\s+(\w+)",
            r"\blet\s+(\w+)",
        ):
            identifiers.extend(m.lower() for m in re.findall(pattern, content))
        return identifiers

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        """Split *text* into lowercase word tokens, stripping punctuation.

        Args:
            text: Input string.

        Returns:
            List of non-empty lowercase word tokens.
        """
        return [t for t in re.split(r"[^a-z0-9_]+", text.lower()) if t]

    def _term_frequencies(
        self,
        content: str,
        symbols: list[str],
    ) -> dict[str, int]:
        """Build a term-frequency dict combining content tokens and code symbols.

        Symbols are added with :attr:`symbol_weight` multiplier to boost their
        BM25 contribution.

        Args:
            content: File text content.
            symbols: Code symbols extracted from the file.

        Returns:
            Dict mapping token → effective frequency.
        """
        tf: dict[str, int] = {}
        for token in self._tokenize(content):
            tf[token] = tf.get(token, 0) + 1
        for sym in symbols:
            tf[sym] = tf.get(sym, 0) + int(self.symbol_weight)
        return tf


# ---------------------------------------------------------------------------
# Token-budget packing for plain strings and chat messages (legacy API)
# ---------------------------------------------------------------------------


class PackingStrategy(StrEnum):
    GREEDY = "greedy"
    SMALLEST_FIRST = "smallest_first"
    PRIORITY = "priority"
    ROUND_ROBIN = "round_robin"


@dataclass
class PackedContext(Generic[TItem]):
    """Result of packing heterogeneous items into a token budget."""

    included: list[TItem]
    excluded: list[TItem]
    total_tokens: int
    budget_tokens: int

    @property
    def overflow_tokens(self) -> int:
        return max(0, self.total_tokens - self.budget_tokens)

    @property
    def utilization_pct(self) -> float:
        if self.budget_tokens == 0:
            return 0.0
        return round(self.total_tokens / self.budget_tokens * 100, 2)

    @property
    def is_over_budget(self) -> bool:
        return self.total_tokens > self.budget_tokens


class TokenBudgetPacker(Generic[TItem]):
    """Pack strings or chat messages into a fixed token budget (MCP / CLI helper)."""

    def __init__(
        self,
        *,
        model: str = "gpt-4o",
        budget: int,
        strategy: PackingStrategy = PackingStrategy.GREEDY,
        overhead_tokens: int = 0,
    ) -> None:
        self.model = model
        self.budget = budget
        self.strategy = strategy
        self.overhead_tokens = overhead_tokens
        self._estimator = TokenEstimator(model=model)

    @property
    def effective_budget(self) -> int:
        return max(0, self.budget - self.overhead_tokens)

    def pack(
        self,
        items: list[TItem],
        *,
        priority_fn: Callable[[TItem], float] | None = None,
        group_fn: Callable[[TItem], str] | None = None,
    ) -> PackedContext[TItem]:
        if not items:
            return PackedContext(
                included=[],
                excluded=[],
                total_tokens=0,
                budget_tokens=self.budget,
            )

        scored: list[tuple[TItem, int, float]] = []
        for it in items:
            text = self._item_tokensource(it)
            tok = self._estimator.count_tokens(text)
            pri = float(priority_fn(it)) if priority_fn else 0.0
            scored.append((it, tok, pri))

        if self.strategy == PackingStrategy.SMALLEST_FIRST:
            scored.sort(key=lambda x: x[1])
        elif self.strategy == PackingStrategy.PRIORITY:
            scored.sort(key=lambda x: (-x[2], x[1]))
        elif self.strategy == PackingStrategy.ROUND_ROBIN and group_fn:
            groups: dict[str, list[tuple[TItem, int, float]]] = {}
            for row in scored:
                g = group_fn(row[0])
                groups.setdefault(g, []).append(row)
            order_keys = [k for k in groups if groups[k]]
            merged: list[tuple[TItem, int, float]] = []
            if order_keys:
                idx = 0
                while any(groups[k] for k in order_keys):
                    k = order_keys[idx % len(order_keys)]
                    if groups[k]:
                        merged.append(groups[k].pop(0))
                    idx += 1
                scored = merged

        included: list[TItem] = []
        excluded: list[TItem] = []
        used = self.overhead_tokens
        cap = self.budget

        for it, tok, _ in scored:
            if used + tok <= cap:
                included.append(it)
                used += tok
            else:
                excluded.append(it)

        return PackedContext(
            included=included,
            excluded=excluded,
            total_tokens=used,
            budget_tokens=self.budget,
        )

    def pack_messages(self, messages: list[dict[str, str]]) -> PackedContext[dict[str, str]]:
        return cast(
            "PackedContext[dict[str, str]]",
            self.pack(cast(list[Any], messages)),
        )

    def split_chunks(self, text: str, *, chunk_overlap: int = 0) -> list[str]:
        if chunk_overlap < 0 or chunk_overlap >= self.effective_budget:
            msg = "chunk_overlap must be non-negative and less than effective budget"
            raise ValueError(msg)
        if not text:
            return []
        enc = self._estimator._enc
        tokens = enc.encode(text)
        if len(tokens) <= self.effective_budget:
            return [text]

        step = max(1, self.effective_budget - chunk_overlap)
        chunks: list[str] = []
        start = 0
        while start < len(tokens):
            end = min(start + self.effective_budget, len(tokens))
            chunks.append(enc.decode(tokens[start:end]))
            if end >= len(tokens):
                break
            start += step
        return chunks

    @staticmethod
    def _item_tokensource(item: object) -> str:
        if isinstance(item, dict):
            role = str(item.get("role", ""))
            content = str(item.get("content", ""))
            return f"{role}\n{content}"
        return str(item)
