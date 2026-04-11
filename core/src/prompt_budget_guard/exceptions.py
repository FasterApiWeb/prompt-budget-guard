"""Exceptions for prompt-budget-guard (pre-send budget checks, etc.)."""

from __future__ import annotations

from prompt_budget_guard.estimator import EstimationResult


class BudgetExceededError(Exception):
    """Raised when a pre-send token estimate exceeds a configured hard cap."""

    def __init__(self, estimate: EstimationResult, budget: int) -> None:
        self.estimate = estimate
        self.budget = budget
        super().__init__(str(self))

    def __str__(self) -> str:
        est = self.estimate
        return (
            f"Budget exceeded: {est.token_count} tokens > {self.budget} limit. "
            f"Estimated cost: ${est.cost_usd:.4f}. Use --force to override."
        )
