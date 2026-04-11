"""Context packing – fit as many items as possible into a token budget."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Callable, Generic, Sequence, TypeVar

from prompt_budget_guard.estimator import TokenEstimator

T = TypeVar("T")


class PackingStrategy(enum.Enum):
    """Strategy for selecting items when filling a token budget."""

    GREEDY = "greedy"
    """Add items in order until the budget is exhausted."""

    PRIORITY = "priority"
    """Sort items by a priority score before packing (highest first)."""

    ROUND_ROBIN = "round_robin"
    """Interleave items from multiple groups/categories."""

    SMALLEST_FIRST = "smallest_first"
    """Fit smaller items first to maximise the number of included items."""


@dataclass
class PackedContext(Generic[T]):
    """Result of a packing operation."""

    included: list[T]
    excluded: list[T]
    total_tokens: int
    budget_tokens: int
    overflow_tokens: int = field(init=False)

    def __post_init__(self) -> None:
        self.overflow_tokens = max(0, self.total_tokens - self.budget_tokens)

    @property
    def utilization_pct(self) -> float:
        """Percentage of the budget consumed (0–100)."""
        if self.budget_tokens == 0:
            return 0.0
        return round(self.total_tokens / self.budget_tokens * 100, 2)

    @property
    def is_over_budget(self) -> bool:
        return self.total_tokens > self.budget_tokens


@dataclass
class PackerItem(Generic[T]):
    """Wrapper that associates a packer item with its serialized text and priority."""

    value: T
    text: str
    token_count: int
    priority: float = 1.0
    group: str = "default"


class ContextPacker(Generic[T]):
    """Pack a collection of items into a fixed token budget.

    Items are any Python objects. You supply a *serializer* callable that
    converts an item to its text representation, which is then token-counted.

    Example::

        packer = ContextPacker[dict](model="gpt-4o", budget=4096)
        messages = [{"role": "user", "content": "..."}, ...]
        packed = packer.pack(messages, serializer=json.dumps)
        print(packed.included)
    """

    def __init__(
        self,
        *,
        model: str = "gpt-4o",
        budget: int,
        strategy: PackingStrategy = PackingStrategy.GREEDY,
        overhead_tokens: int = 0,
    ) -> None:
        """
        Args:
            model: The LLM model name (used for tokenisation).
            budget: Maximum number of tokens allowed.
            strategy: How to select and order items.
            overhead_tokens: Fixed overhead to subtract from *budget*
                (e.g. system prompt tokens already counted elsewhere).
        """
        self.model = model
        self.budget = budget
        self.strategy = strategy
        self.overhead_tokens = overhead_tokens
        self._estimator = TokenEstimator(model=model)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def effective_budget(self) -> int:
        """Budget minus any fixed overhead."""
        return max(0, self.budget - self.overhead_tokens)

    def pack(
        self,
        items: Sequence[T],
        *,
        serializer: Callable[[T], str] = str,
        priority_fn: Callable[[T], float] | None = None,
        group_fn: Callable[[T], str] | None = None,
    ) -> PackedContext[T]:
        """Pack *items* into the configured token budget.

        Args:
            items: The items to pack.
            serializer: Converts an item to a string for token counting.
            priority_fn: Returns a priority score for an item (higher = more
                important). Only used with ``PRIORITY`` strategy.
            group_fn: Returns a group label for an item. Only used with
                ``ROUND_ROBIN`` strategy.

        Returns:
            A :class:`PackedContext` describing what fit and what did not.
        """
        wrapped = self._wrap_items(items, serializer, priority_fn, group_fn)
        ordered = self._apply_strategy(wrapped)
        return self._fill_budget(ordered, items)

    def pack_messages(
        self,
        messages: list[dict[str, Any]],
        *,
        priority_fn: Callable[[dict[str, Any]], float] | None = None,
    ) -> PackedContext[dict[str, Any]]:
        """Convenience wrapper for chat message lists.

        Estimates tokens using the chat-aware formula (role + overhead).
        """

        def _message_serializer(msg: dict[str, Any]) -> str:
            role = msg.get("role", "")
            content = msg.get("content", "")
            return f"{role}: {content}"

        return self.pack(
            messages,
            serializer=_message_serializer,
            priority_fn=priority_fn,
        )

    def split_chunks(
        self,
        text: str,
        *,
        chunk_overlap: int = 0,
    ) -> list[str]:
        """Split *text* into chunks that each fit within the effective budget.

        Args:
            text: The text to split.
            chunk_overlap: Number of tokens to repeat at the start of each
                subsequent chunk (sliding-window style).

        Returns:
            List of text chunks.
        """
        if chunk_overlap >= self.effective_budget:
            raise ValueError("chunk_overlap must be smaller than effective_budget")

        enc = self._estimator._encoding
        all_tokens = enc.encode(text)
        step = self.effective_budget - chunk_overlap
        chunks: list[str] = []
        start = 0
        while start < len(all_tokens):
            chunk_tokens = all_tokens[start : start + self.effective_budget]
            chunks.append(enc.decode(chunk_tokens))
            start += step
        return chunks

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _wrap_items(
        self,
        items: Sequence[T],
        serializer: Callable[[T], str],
        priority_fn: Callable[[T], float] | None,
        group_fn: Callable[[T], str] | None,
    ) -> list[PackerItem[T]]:
        wrapped: list[PackerItem[T]] = []
        for item in items:
            text = serializer(item)
            token_count = self._estimator.count_tokens(text)
            priority = priority_fn(item) if priority_fn else 1.0
            group = group_fn(item) if group_fn else "default"
            wrapped.append(
                PackerItem(
                    value=item,
                    text=text,
                    token_count=token_count,
                    priority=priority,
                    group=group,
                )
            )
        return wrapped

    def _apply_strategy(self, wrapped: list[PackerItem[T]]) -> list[PackerItem[T]]:
        if self.strategy == PackingStrategy.GREEDY:
            return wrapped

        if self.strategy == PackingStrategy.PRIORITY:
            return sorted(wrapped, key=lambda x: x.priority, reverse=True)

        if self.strategy == PackingStrategy.SMALLEST_FIRST:
            return sorted(wrapped, key=lambda x: x.token_count)

        if self.strategy == PackingStrategy.ROUND_ROBIN:
            return self._round_robin_order(wrapped)

        return wrapped

    @staticmethod
    def _round_robin_order(wrapped: list[PackerItem[T]]) -> list[PackerItem[T]]:
        from collections import defaultdict

        groups: dict[str, list[PackerItem[T]]] = defaultdict(list)
        for item in wrapped:
            groups[item.group].append(item)

        ordered: list[PackerItem[T]] = []
        group_lists = list(groups.values())
        max_len = max((len(g) for g in group_lists), default=0)
        for i in range(max_len):
            for g in group_lists:
                if i < len(g):
                    ordered.append(g[i])
        return ordered

    def _fill_budget(
        self,
        ordered: list[PackerItem[T]],
        original_items: Sequence[T],
    ) -> PackedContext[T]:
        included: list[T] = []
        excluded: list[T] = []
        used_tokens = 0
        included_set: set[int] = set()

        for item in ordered:
            if used_tokens + item.token_count <= self.effective_budget:
                included.append(item.value)
                used_tokens += item.token_count
                included_set.add(id(item.value))
            else:
                excluded.append(item.value)

        # Preserve original order for included items
        included_ordered = [i for i in original_items if id(i) in included_set]

        return PackedContext(
            included=included_ordered,
            excluded=excluded,
            total_tokens=used_tokens,
            budget_tokens=self.effective_budget,
        )
