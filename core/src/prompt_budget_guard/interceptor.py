"""Pre-send ``claude`` CLI wrapper: estimate, budget check, log, run, reconcile."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from dataclasses import dataclass
from typing import Any

from prompt_budget_guard.estimator import EstimationResult, TokenEstimator
from prompt_budget_guard.exceptions import BudgetExceededError
from prompt_budget_guard.tracker import UsageTracker, _compute_cost


@dataclass(frozen=True, slots=True)
class InterceptResult:
    """Outcome of a wrapped ``claude`` invocation."""

    estimate: EstimationResult
    actual_tokens: int
    delta_pct: float
    cost_usd: float


_MODEL_ALIASES: dict[str, str] = {
    "haiku": "claude-haiku-4-5",
    "sonnet": "claude-sonnet-4-6",
    "opus": "claude-opus-4-6",
}


def _resolve_model_flag(raw: str | None) -> str:
    if not raw:
        return _MODEL_ALIASES["sonnet"]
    key = raw.strip().lower()
    if key in _MODEL_ALIASES:
        return _MODEL_ALIASES[key]
    return raw


def _strip_quotes(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return s[1:-1]
    return s


def parse_claude_argv(args: list[str]) -> tuple[str, str]:
    """Extract assembled prompt text, model id, and argv slice consumed for prompt flags.

    Recognises ``--system-prompt``, ``-p`` / ``--prompt``, and ``--model`` / ``-m``.
    """
    system_parts: list[str] = []
    user_parts: list[str] = []
    model: str | None = None
    i = 0
    n = len(args)
    while i < n:
        a = args[i]
        if a in ("--system-prompt", "--system"):
            i += 1
            if i < n:
                system_parts.append(_strip_quotes(args[i]))
            i += 1
            continue
        if a in ("-p", "--prompt"):
            i += 1
            if i < n:
                user_parts.append(_strip_quotes(args[i]))
            i += 1
            continue
        if a in ("--model", "-m"):
            i += 1
            if i < n:
                model = args[i]
            i += 1
            continue
        if a.startswith("--system-prompt="):
            system_parts.append(_strip_quotes(a.split("=", 1)[1]))
            i += 1
            continue
        if a.startswith("--prompt="):
            user_parts.append(_strip_quotes(a.split("=", 1)[1]))
            i += 1
            continue
        if a.startswith("--model="):
            model = a.split("=", 1)[1]
            i += 1
            continue
        i += 1

    chunks: list[str] = []
    if system_parts:
        chunks.append("\n\n".join(system_parts))
    if user_parts:
        chunks.append("\n\n".join(user_parts))
    text = "\n\n".join(chunks).strip()
    mid = _resolve_model_flag(model)
    return text, mid


def _stderr_warn_critical(msg: str) -> None:
    red = "\033[33;1m" if sys.stderr.isatty() else ""
    reset = "\033[0m" if sys.stderr.isatty() else ""
    sys.stderr.write(f"{red}pbg: {msg}{reset}\n")


def _extract_usage_from_json(obj: dict[str, Any]) -> tuple[int, int] | None:
    """Return ``(input_tokens, output_tokens)`` from nested Claude result JSON."""
    for key in ("usage", "metrics", "result"):
        u = obj.get(key)
        if isinstance(u, dict):
            inp = u.get("input_tokens") or u.get("prompt_tokens") or u.get("tokens_in")
            out = u.get("output_tokens") or u.get("completion_tokens") or u.get("tokens_out")
            if inp is not None or out is not None:
                return int(inp or 0), int(out or 0)
    inp = obj.get("input_tokens") or obj.get("prompt_tokens")
    out = obj.get("output_tokens") or obj.get("completion_tokens")
    if inp is not None or out is not None:
        return int(inp or 0), int(out or 0)
    return None


def parse_claude_output_for_usage(stdout: str) -> tuple[int, int] | None:
    """Parse final token usage from ``claude`` stdout (whole buffer or last JSON line)."""
    text = stdout.strip()
    if not text:
        return None
    for chunk in (text, *reversed(text.splitlines())):
        chunk = chunk.strip()
        if not chunk or not chunk.startswith("{"):
            continue
        try:
            obj = json.loads(chunk)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            u = _extract_usage_from_json(obj)
            if u is not None:
                return u
    return None


class ClaudeInterceptor:
    """Wrap the ``claude`` binary: pre-estimate, optional hard budget, log, stream, reconcile."""

    def __init__(
        self,
        *,
        tracker: UsageTracker,
        claude_executable: str = "claude",
        estimator: TokenEstimator | None = None,
    ) -> None:
        self._tracker = tracker
        self._claude = str(claude_executable)
        self._estimator = estimator

    def wrap_call(
        self,
        args: list[str],
        budget_tokens: int | None,
        *,
        stream_stdout: bool = True,
    ) -> InterceptResult:
        text, model_id = parse_claude_argv(args)
        if not text:
            text = "(empty prompt)"
        est = self._estimator or TokenEstimator(model=model_id)
        estimate = est.estimate(text, model_id)

        if budget_tokens is not None and estimate.token_count > budget_tokens:
            raise BudgetExceededError(estimate, budget_tokens)

        if estimate.warning_level == "critical":
            _stderr_warn_critical(
                f"High context usage (~{estimate.window_pct:.1f}% of window); "
                f"~{estimate.token_count} tokens, est. ${estimate.cost_usd:.4f}",
            )

        pending_meta: dict[str, Any] = {
            "interceptor": "claude",
            "status": "pending",
            "argv_preview": " ".join(args[:12]),
        }
        rid = self._tracker.record(
            model=model_id,
            prompt_tokens=estimate.token_count,
            completion_tokens=0,
            cost_usd=estimate.cost_usd,
            surface="cli",
            metadata=pending_meta,
        )

        proc = subprocess.Popen(
            [self._claude, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        out_buf: list[str] = []
        err_buf: list[str] = []

        def _drain_stderr() -> None:
            if proc.stderr is None:
                return
            for line in proc.stderr:
                err_buf.append(line)

        t_err = threading.Thread(target=_drain_stderr, daemon=True)
        t_err.start()

        assert proc.stdout is not None
        for line in proc.stdout:
            out_buf.append(line)
            if stream_stdout:
                sys.stdout.write(line)
                sys.stdout.flush()
        proc.wait(timeout=None)
        t_err.join(timeout=5)
        stderr_data = "".join(err_buf)
        if stderr_data and not stream_stdout:
            sys.stderr.write(stderr_data)

        full_out = "".join(out_buf)
        usage = parse_claude_output_for_usage(full_out)
        if usage is None:
            actual_in = estimate.token_count
            actual_out = estimate.tokens_out_est
        else:
            actual_in, actual_out = usage

        actual_total = actual_in + actual_out
        est_total = estimate.token_count + estimate.tokens_out_est
        delta_pct = (
            round((actual_total - est_total) / est_total * 100.0, 4) if est_total > 0 else 0.0
        )
        final_cost = _compute_cost(model_id, actual_in, actual_out)

        self._tracker.update_record(
            rid,
            prompt_tokens=actual_in,
            completion_tokens=actual_out,
            cost_usd=final_cost,
            metadata={"status": "complete", "interceptor": "claude"},
        )

        return InterceptResult(
            estimate=estimate,
            actual_tokens=actual_total,
            delta_pct=delta_pct,
            cost_usd=final_cost,
        )
