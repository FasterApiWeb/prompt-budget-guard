"""pbg — Prompt Budget Guard CLI (Click)."""

from __future__ import annotations

import contextlib
import csv
import difflib
import re
import importlib.resources
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import webbrowser
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Final

import click
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from pbg_cli.dashboard_data import write_dashboard_data
from prompt_budget_guard import __version__ as core_version
from prompt_budget_guard.compressor import PromptCompressor, Strategy
from prompt_budget_guard.estimator import TokenEstimator
from prompt_budget_guard.packer import ContextPacker as FileContextPacker
from prompt_budget_guard.tracker import UsageTracker

console = Console()
err_console = Console(stderr=True)

PBG_DB_ENV: Final[str] = "PBG_DB"
MODEL_ALIASES: Final[dict[str, str]] = {
    "haiku": "haiku",
    "sonnet": "sonnet",
    "opus": "opus",
}

# Full ids for TokenEstimator / pricing.toml
MODEL_IDS: Final[dict[str, str]] = {
    "haiku": "claude-haiku-4-5",
    "sonnet": "claude-sonnet-4-6",
    "opus": "claude-opus-4-6",
}


def _repo_root() -> Path:
    # cli/src/pbg_cli/cli.py -> repo root
    return Path(__file__).resolve().parents[3]


def _db_path() -> str:
    return os.environ.get(PBG_DB_ENV, "usage.db")


def _tracker() -> UsageTracker:
    return UsageTracker(_db_path())


def _fmt_money(x: float) -> str:
    return f"${x:.4f}"


def _estimate_json_payload(
    text: str,
    model_key: str,
) -> dict[str, Any]:
    fam = _resolve_model(model_key)
    model_id = MODEL_IDS[fam]
    est = TokenEstimator(model=model_id)
    r = est.estimate(text, model_id)
    level = "warning" if r.warning_level == "warn" else r.warning_level
    return {
        "tokens": r.token_count,
        "cost_usd": r.cost_usd,
        "window_pct": r.window_pct,
        "warning_level": level,
        "model": r.model,
        "context_limit": r.context_limit,
    }


def _estimate_compare_json(text: str) -> dict[str, Any]:
    """Haiku / Sonnet / Opus comparison for editor hovers."""
    rows: list[dict[str, Any]] = []
    for fam, model_id in MODEL_IDS.items():
        est = TokenEstimator(model=model_id)
        r = est.estimate(text, model_id)
        wl = "warning" if r.warning_level == "warn" else r.warning_level
        rows.append(
            {
                "family": fam,
                "model": r.model,
                "tokens": r.token_count,
                "cost_usd": r.cost_usd,
                "window_pct": r.window_pct,
                "warning_level": wl,
            }
        )
    return {"models": rows}


def _budget_status_json(tracker: UsageTracker, project: str) -> dict[str, Any]:
    """Daily token budget consumption for VS Code alerts."""
    now = datetime.now(tz=UTC)
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    summ = tracker.summarize(project=project, since=start_today)
    row = tracker._conn.execute(
        "SELECT limit_tokens, limit_usd FROM budgets WHERE period = 'daily' AND project = ?",
        (project,),
    ).fetchone()
    limit_tok = int(row["limit_tokens"]) if row else 0
    limit_usd = float(row["limit_usd"]) if row else 0.0
    used_tok = summ.total_tokens
    used_usd = float(summ.total_cost_usd)
    pct_used = (used_tok / limit_tok * 100.0) if limit_tok > 0 else 0.0
    over_budget = limit_tok > 0 and used_tok > limit_tok
    remaining_usd = max(0.0, limit_usd - used_usd) if limit_usd > 0 else 0.0
    return {
        "project": project,
        "pct_used": round(pct_used, 4),
        "used_tokens": used_tok,
        "limit_tokens": limit_tok,
        "used_usd": round(used_usd, 8),
        "spend_usd_today": round(used_usd, 8),
        "limit_usd": limit_usd,
        "remaining_usd": round(remaining_usd, 8),
        "over_budget": over_budget,
        "daily_token_budget": limit_tok,
    }


def _window_bar(pct: float | None, width: int = 24) -> Text:
    if pct is None:
        return Text("n/a", style="dim")
    p = max(0.0, min(100.0, pct * 100 if pct <= 1.0 else pct))
    filled = round(p / 100.0 * width)
    bar = "█" * filled + "░" * (width - filled)
    if p < 50:
        style = "green"
    elif p < 80:
        style = "yellow"
    else:
        style = "red"
    return Text(f"{bar} {p:.1f}%", style=style)


def _resolve_model(name: str) -> str:
    key = name.lower().strip()
    if key not in MODEL_ALIASES:
        allowed = ", ".join(MODEL_ALIASES)
        raise click.BadParameter(f"expected one of: {allowed}", param_hint="--model")
    return MODEL_ALIASES[key]


@click.group()
@click.version_option(version="0.2.0", prog_name="pbg")
def main() -> None:
    """Prompt Budget Guard — tokens, cost, pack, compress, usage."""


@main.command("estimate")
@click.argument("prompt", required=False, default="")
@click.option("--model", type=click.Choice(["haiku", "sonnet", "opus"]), default="sonnet")
@click.option("--compare", is_flag=True, help="Show Haiku / Sonnet / Opus side-by-side.")
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable JSON on stdout.")
@click.option("--dry-run", is_flag=True, help="Print plan only (same output, no side effects).")
def estimate_cmd(prompt: str, model: str, compare: bool, as_json: bool, dry_run: bool) -> None:
    """Estimate tokens and cost for PROMPT (stdin if empty and tty redirected)."""
    _ = dry_run
    text = prompt
    if not text and not sys.stdin.isatty():
        text = sys.stdin.read()
    if not text.strip():
        raise click.UsageError("Provide PROMPT or pipe text on stdin.")

    if compare:
        if as_json:
            click.echo(json.dumps(_estimate_compare_json(text), indent=2))
            return
        table = Table(title="Model comparison (same prompt)", box=box.ROUNDED)
        table.add_column("Model", style="cyan")
        table.add_column("Tokens", justify="right")
        table.add_column("Cost (est.)", justify="right")
        table.add_column("Window", justify="left")

        for fam in ("haiku", "sonnet", "opus"):
            model_id = MODEL_IDS[fam]
            est = TokenEstimator(model=model_id)
            r = est.estimate(text, model_id)
            util = r.utilization_pct
            pct_display = util * 100 if util is not None else None
            bar = _window_bar(pct_display / 100.0 if pct_display is not None else None)
            table.add_row(
                fam.title(),
                str(r.token_count),
                _fmt_money(r.cost_usd),
                bar,
            )
        console.print(table)
        return

    fam = _resolve_model(model)
    if as_json:
        click.echo(json.dumps(_estimate_json_payload(text, fam), indent=2))
        return
    model_id = MODEL_IDS[fam]
    est = TokenEstimator(model=model_id)
    r = est.estimate(text, model_id)
    console.print(f"model={r.model}  tokens={r.token_count}  encoding={r.encoding_name}")
    console.print(f"cost (est.)={_fmt_money(r.cost_usd)}  context={r.context_limit}")
    util = r.utilization_pct
    pct = util * 100 if util is not None else None
    console.print(_window_bar(pct / 100.0 if pct is not None else None))


_CODE_RE = re.compile(
    r"```|def |class |function |import |#include|SELECT |FROM |WHERE ",
)
_MULTI_FILE_RE = re.compile(
    r"\b(files?|path|module|component|import|require)\b.{0,60}\b(and|multiple|several|across)\b",
    re.IGNORECASE,
)
_ARCHITECT_RE = re.compile(
    r"\b(analyze|architect|design|compare|refactor|evaluate|review|optimize)\b",
    re.IGNORECASE,
)


def _suggest_model_logic(text: str) -> tuple[str, str]:
    """Return (family, reason) for the best Claude model given complexity signals."""
    words = text.split()
    word_count = len(words)
    has_code = bool(_CODE_RE.search(text))
    has_multi_file = bool(_MULTI_FILE_RE.search(text))
    has_architect = bool(_ARCHITECT_RE.search(text))

    if has_code and has_architect:
        return "opus", "Code combined with architectural-complexity keywords detected"
    if has_code or has_multi_file:
        return "sonnet", "Code or multi-file context detected — reasoning model recommended"
    if has_architect:
        return "sonnet", "Analytical/architectural keywords detected"
    if word_count < 100:
        return "haiku", f"Short simple question ({word_count} words, no code)"
    return "sonnet", f"Moderate complexity ({word_count} words)"


@main.command("suggest_model")
@click.argument("prompt", required=False, default="")
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable JSON on stdout.")
def suggest_model_cmd(prompt: str, as_json: bool) -> None:
    """Recommend the best Claude model family for PROMPT based on complexity signals."""
    text = prompt
    if not text and not sys.stdin.isatty():
        text = sys.stdin.read()
    if not text.strip():
        raise click.UsageError("Provide PROMPT or pipe text on stdin.")

    recommended, reason = _suggest_model_logic(text)
    compare = _estimate_compare_json(text)
    models_list: list[dict[str, Any]] = compare["models"]
    tokens: int = models_list[0]["tokens"] if models_list else 0

    result: dict[str, Any] = {
        "recommended": recommended,
        "recommended_id": MODEL_IDS[recommended],
        "recommended_flag": f"--model {MODEL_IDS[recommended]}",
        "reason": reason,
        "tokens": tokens,
        "models": [
            {
                "family": m["family"],
                "model": m["model"],
                "tokens": m["tokens"],
                "cost_usd": m["cost_usd"],
            }
            for m in models_list
        ],
    }

    if as_json:
        click.echo(json.dumps(result, indent=2))
        return

    rec_cost = next((m["cost_usd"] for m in models_list if m["family"] == recommended), 0.0)
    rec_id = MODEL_IDS[recommended]
    console.print(
        Panel(
            f"[bold green]Recommended:[/bold green] {recommended.title()} ({rec_id})\n"
            f"[dim]Reason:[/dim] {reason}\n"
            f"[dim]Tokens:[/dim] {tokens}\n"
            f"[dim]Estimated cost:[/dim] {_fmt_money(rec_cost)}\n"
            f"[dim]CLI flag:[/dim] --model {rec_id}",
            title="pbg: Model Recommendation",
            box=box.ROUNDED,
        )
    )
    tbl = Table(title="All models", box=box.SIMPLE)
    tbl.add_column("Model")
    tbl.add_column("Tokens", justify="right")
    tbl.add_column("Cost (est.)", justify="right")
    for m in models_list:
        style = "bold green" if m["family"] == recommended else ""
        tbl.add_row(m["family"].title(), str(m["tokens"]), _fmt_money(m["cost_usd"]), style=style)
    console.print(tbl)


@main.command("pack")
@click.argument("files", nargs=-1, type=click.Path(exists=True, path_type=Path))
@click.option("--budget", type=int, required=True, help="Token budget.")
@click.option("--query", default="", show_default=True, help="BM25 relevance query.")
@click.option(
    "--pin",
    multiple=True,
    type=click.Path(exists=True, path_type=Path),
    help="Always include.",
)
@click.option("--model", default="sonnet", type=click.Choice(["haiku", "sonnet", "opus"]))
def pack_cmd(
    files: tuple[Path, ...],
    budget: int,
    query: str,
    pin: tuple[Path, ...],
    model: str,
) -> None:
    """Pack FILES into --budget tokens (BM25 when --query set)."""
    if not files and not pin:
        raise click.UsageError("Provide FILES and/or --pin.")
    fam = _resolve_model(model)
    packer = FileContextPacker(model=MODEL_IDS[fam])
    ordered: list[Path] = []
    seen: set[Path] = set()
    for p in pin:
        rp = p.resolve()
        if rp not in seen:
            ordered.append(p)
            seen.add(rp)
    for p in files:
        rp = p.resolve()
        if rp not in seen:
            ordered.append(p)
            seen.add(rp)
    q = query or " ".join(f.name for f in ordered)
    pinned = [Path(x) for x in pin]
    result = packer.pack(ordered, budget_tokens=budget, query=q, pinned=pinned or None)
    for p in result.included:
        console.print(str(p))


@main.command("compress")
@click.argument("prompt", required=False, default="")
@click.option("--show-diff", is_flag=True, help="Show unified diff of compression.")
@click.option(
    "--target-tokens",
    type=int,
    default=None,
    help="Max tokens (default: half of input).",
)
def compress_cmd(prompt: str, show_diff: bool, target_tokens: int | None) -> None:
    """Compress PROMPT toward a smaller token footprint."""
    text = prompt
    if not text and not sys.stdin.isatty():
        text = sys.stdin.read()
    if not text.strip():
        raise click.UsageError("Provide PROMPT or pipe on stdin.")
    est = TokenEstimator(model=MODEL_IDS["sonnet"])
    n = est.count_tokens(text)
    target = target_tokens if target_tokens is not None else max(256, n // 2)
    pc = PromptCompressor(
        target_tokens=target,
        model="claude-sonnet-4-6",
        strategy=Strategy.ELLIPSIS_MIDDLE,
    )
    res = pc.compress(text)
    if show_diff:
        diff = difflib.unified_diff(
            text.splitlines(keepends=True),
            res.text.splitlines(keepends=True),
            fromfile="before",
            tofile="after",
        )
        console.print("".join(diff), end="")
    console.print(res.text)


@main.command("diff")
@click.argument("prompt_or_file", required=False, default="")
@click.option(
    "--file",
    "file_path",
    type=click.Path(exists=True, path_type=Path),
    default=None,
    help="Read prompt from file.",
)
@click.option("--stdin", "from_stdin", is_flag=True, help="Read prompt from stdin pipe.")
@click.option(
    "--model",
    type=click.Choice(["haiku", "sonnet", "opus"]),
    default="sonnet",
    show_default=True,
)
@click.option("--show-text", is_flag=True, help="Show unified diff of original vs compressed.")
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable JSON.")
def diff_cmd(
    prompt_or_file: str,
    file_path: Path | None,
    from_stdin: bool,
    model: str,
    show_text: bool,
    as_json: bool,
) -> None:
    """Side-by-side token diff: original vs compressed prompt.

    \b
    Usage:
      pbg diff "your prompt text" [--model sonnet] [--show-text]
      pbg diff --file system_prompt.txt
      pbg diff --stdin   (reads from pipe)
    """
    # Resolve input text
    text = ""
    if from_stdin or (not prompt_or_file and not file_path and not sys.stdin.isatty()):
        text = sys.stdin.read()
    elif file_path is not None:
        text = file_path.read_text(encoding="utf-8")
    elif prompt_or_file:
        p = Path(prompt_or_file)
        try:
            is_file = p.is_file()
        except OSError:
            is_file = False
        text = p.read_text(encoding="utf-8") if is_file else prompt_or_file

    if not text.strip():
        raise click.UsageError("Provide PROMPT, --file, or pipe on --stdin.")

    # Resolve model
    fam = _resolve_model(model)
    model_id = MODEL_IDS[fam]

    # Estimate original tokens and cost
    est = TokenEstimator(model=model_id)
    orig_tokens = est.count_tokens(text)
    orig_result = est.estimate(text, model_id)
    cost_original = orig_result.cost_usd

    # Compress
    pc = PromptCompressor(
        target_tokens=max(256, orig_tokens // 2),
        model=model_id,
        strategy=Strategy.ELLIPSIS_MIDDLE,
    )
    res = pc.compress(text)
    compressed_tokens = res.compressed_tokens
    cost_compressed = est.estimate(res.text, model_id).cost_usd
    savings_pct = res.savings_pct
    cost_savings = max(0.0, cost_original - cost_compressed)

    # Cache eligibility: use structural hints if available, else threshold check
    cache_min = 1_024
    hints = pc.get_cache_hints(text)
    if hints:
        cache_eligible_tokens = sum(h.tokens for h in hints)
    elif orig_tokens >= cache_min:
        cache_eligible_tokens = orig_tokens
    else:
        cache_eligible_tokens = 0

    if as_json:
        payload = {
            "original_tokens": orig_tokens,
            "compressed_tokens": compressed_tokens,
            "savings_pct": round(savings_pct, 2),
            "cost_original": round(cost_original, 8),
            "cost_compressed": round(cost_compressed, 8),
            "cost_savings": round(cost_savings, 8),
            "cache_eligible_tokens": cache_eligible_tokens,
        }
        click.echo(json.dumps(payload, indent=2))
        return

    # Build rich panel table
    bar_width = 10

    def _filled_bar(pct: float) -> str:
        filled = round(max(0.0, min(100.0, pct)) / 100.0 * bar_width)
        return "█" * filled + " " * (bar_width - filled)

    def _ghost_bar(pct: float) -> str:
        filled = round(max(0.0, min(100.0, pct)) / 100.0 * bar_width)
        return "░" * filled + " " * (bar_width - filled)

    comp_pct = (compressed_tokens / orig_tokens * 100.0) if orig_tokens > 0 else 0.0

    table = Table(box=box.ROUNDED, show_header=False, padding=(0, 1))
    table.add_column("Label", style="bold", min_width=12)
    table.add_column("Tokens", justify="right", min_width=11)
    table.add_column("Cost", justify="right", min_width=9)
    table.add_column("Bar", min_width=12)
    table.add_column("Pct", justify="right", min_width=5)

    table.add_row(
        "ORIGINAL",
        f"{orig_tokens:,} tokens",
        _fmt_money(cost_original),
        Text(_filled_bar(100.0), style="green"),
        "100%",
    )
    table.add_row(
        "COMPRESSED",
        f"{compressed_tokens:,} tokens",
        _fmt_money(cost_compressed),
        Text(_filled_bar(comp_pct), style="cyan"),
        f"{comp_pct:.0f}%",
    )
    table.add_row(
        "SAVINGS",
        f"{res.tokens_saved:,} tokens",
        _fmt_money(cost_savings),
        Text(_ghost_bar(savings_pct), style="yellow"),
        f"{savings_pct:.0f}%",
    )

    console.print(table)

    if cache_eligible_tokens > 0:
        console.print(
            f"Cache hint: first [cyan]{cache_eligible_tokens:,}[/cyan] tokens are "
            "cache-eligible (saves ~90% on repeat calls)"
        )

    if show_text:
        diff_lines = difflib.unified_diff(
            text.splitlines(keepends=True),
            res.text.splitlines(keepends=True),
            fromfile="original",
            tofile="compressed",
        )
        console.print("".join(diff_lines), end="")


@main.command("dashboard")
@click.option(
    "--data-dir",
    type=click.Path(path_type=Path),
    default=".",
    show_default=True,
    help="Directory for dashboard_data.json and dashboard.html.",
)
@click.option(
    "--port",
    default=8080,
    show_default=True,
    help="Port for the local preview server.",
)
@click.option(
    "--no-serve",
    is_flag=True,
    help="Only write dashboard_data.json and dashboard.html; do not start HTTP.",
)
@click.option("--no-open", is_flag=True, help="Do not open a browser when serving.")
def dashboard_cmd(
    data_dir: Path,
    port: int,
    no_serve: bool,
    no_open: bool,
) -> None:
    """Write dashboard_data.json + static dashboard.html; optionally serve locally."""
    data_dir = data_dir.resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    tracker = _tracker()
    json_path = data_dir / "dashboard_data.json"
    html_path = data_dir / "dashboard.html"
    write_dashboard_data(tracker, str(json_path))

    ref = importlib.resources.files("pbg_cli").joinpath("dashboard.html")
    with importlib.resources.as_file(ref) as bundled:
        shutil.copy2(bundled, html_path)

    console.print(f"Wrote [cyan]{json_path}[/cyan] and [cyan]{html_path}[/cyan]")

    if no_serve:
        console.print(
            "Open dashboard.html via a local server (same folder) so Chart.js can fetch JSON.",
        )
        return

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0].rstrip("/") or "/"
            if path == "/favicon.ico":
                self.send_response(404)
                self.end_headers()
                return
            if path in ("/", "/index.html"):
                file_path = html_path
                ctype = "text/html; charset=utf-8"
            elif path == "/dashboard_data.json":
                file_path = json_path
                ctype = "application/json; charset=utf-8"
            else:
                self.send_response(404)
                self.end_headers()
                return
            body = file_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"

    def _open_later() -> None:
        import time

        time.sleep(0.25)
        if not no_open:
            with contextlib.suppress(OSError):
                webbrowser.open(url)

    threading.Thread(target=_open_later, daemon=True).start()
    console.print(f"Serving [link={url}]{url}[/link] (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()


@main.group("budget")
def budget_grp() -> None:
    """Token / spend budgets."""


@budget_grp.command("set")
@click.option("--daily", type=int, required=True, help="Daily token cap (0 = unset).")
@click.option("--project", default="default", show_default=True)
def budget_set(daily: int, project: str) -> None:
    """Store a daily token budget for --project."""
    tr = _tracker()
    now = datetime.now(tz=UTC).isoformat()
    tr._conn.execute(
        """
        INSERT INTO budgets (period, project, limit_tokens, limit_usd, created_at)
        VALUES ('daily', ?, ?, 0.0, ?)
        ON CONFLICT(project, period) DO UPDATE SET
            limit_tokens = excluded.limit_tokens,
            created_at = excluded.created_at
        """,
        (project, daily, now),
    )
    tr._conn.commit()
    console.print(f"Set daily token budget for project {project!r}: {daily}")


@budget_grp.command("check")
@click.option("--project", default="default", show_default=True)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON for tooling (VS Code).")
def budget_check(project: str, as_json: bool) -> None:
    """Show daily budget consumption vs today's usage."""
    tr = _tracker()
    if as_json:
        click.echo(json.dumps(_budget_status_json(tr, project), indent=2))
        return
    st = _budget_status_json(tr, project)
    console.print(
        f"project={st['project']}  used={st['used_tokens']} / {st['limit_tokens']} tok  "
        f"({st['pct_used']:.1f}%)  over_budget={st['over_budget']}",
    )


@main.command("report")
@click.option("--week", is_flag=True)
@click.option("--month", is_flag=True)
@click.option("--today", is_flag=True, help="Since midnight UTC today.")
@click.option("--project", default=None)
@click.option("--by-surface", is_flag=True, help="Split totals by cli / vscode / mcp.")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON for tooling (VS Code).")
def report_cmd(
    week: bool,
    month: bool,
    today: bool,
    project: str | None,
    by_surface: bool,
    as_json: bool,
) -> None:
    """Summarize usage vs budget; exit 1 if over daily token budget."""
    flags = sum(1 for f in (week, month, today) if f)
    if flags > 1:
        raise click.UsageError("Use only one of --week, --month, or --today.")
    since: datetime | None = None
    if week:
        since = datetime.now(tz=UTC) - timedelta(days=7)
    elif month:
        since = datetime.now(tz=UTC) - timedelta(days=30)
    elif today:
        since = datetime.now(tz=UTC).replace(hour=0, minute=0, second=0, microsecond=0)

    tr = _tracker()
    proj = project or "default"

    if as_json:
        if by_surface:
            raise click.UsageError("--json cannot be combined with --by-surface.")
        summary = tr.summarize(project=project, since=since)
        row = tr._conn.execute(
            "SELECT limit_tokens, limit_usd FROM budgets WHERE period = 'daily' AND project = ?",
            (proj,),
        ).fetchone()
        limit = int(row["limit_tokens"]) if row else 0
        limit_usd = float(row["limit_usd"]) if row and row["limit_usd"] is not None else 0.0
        over = limit > 0 and summary.total_tokens > limit
        payload = {
            "project": proj,
            "since": since.isoformat() if since else None,
            "spend_usd": round(float(summary.total_cost_usd), 8),
            "tokens": summary.total_tokens,
            "records": summary.total_records,
            "daily_token_budget": limit,
            "daily_limit_usd": round(limit_usd, 8),
            "has_daily_budget": limit > 0 or limit_usd > 0,
            "over_daily_token_budget": over,
        }
        click.echo(json.dumps(payload, indent=2))
        return

    if by_surface:
        for label in ("cli", "vscode", "mcp"):
            s = tr.summarize(project=project, surface=label, since=since)
            body = (
                f"[bold]{label}[/bold]\n"
                f"records={s.total_records}  tokens={s.total_tokens}  "
                f"cost={_fmt_money(s.total_cost_usd)}"
            )
            console.print(Panel.fit(body))
        summary = tr.summarize(project=project, since=since)
    else:
        summary = tr.summarize(project=project, since=since)

    tot = summary.total_tokens
    cost = _fmt_money(summary.total_cost_usd)
    console.print(f"records={summary.total_records}  tokens={tot}  cost={cost}")
    if summary.period_start:
        console.print(f"period: {summary.period_start} → {summary.period_end}")

    row = tr._conn.execute(
        "SELECT limit_tokens FROM budgets WHERE period = 'daily' AND project = ?",
        (proj,),
    ).fetchone()
    limit = int(row["limit_tokens"]) if row else 0
    over = limit > 0 and summary.total_tokens > limit
    if limit:
        console.print(f"daily budget: {limit} tokens  used: {summary.total_tokens}")
    if over:
        console.print("[red]Over daily token budget.[/red]")
        raise SystemExit(1)


@main.command("export")
@click.option("--csv", "as_csv", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.option("--since", default=None, help="ISO date YYYY-MM-DD (UTC start of day).")
def export_cmd(as_csv: bool, as_json: bool, since: str | None) -> None:
    """Export usage rows to stdout."""
    if as_csv and as_json:
        raise click.UsageError("Choose one of --csv or --json.")
    if not as_csv and not as_json:
        as_csv = True
    since_dt: datetime | None = None
    if since:
        since_dt = datetime.fromisoformat(since).replace(tzinfo=UTC)
    tr = _tracker()
    recs = tr.get_records(since=since_dt)

    if as_json:
        data = [
            {
                "id": r.id,
                "ts": r.timestamp,
                "model": r.model,
                "project": r.project,
                "tokens_in": r.prompt_tokens,
                "tokens_out": r.completion_tokens,
                "cost_usd": r.cost_usd,
                "surface": r.surface,
            }
            for r in recs
        ]
        click.echo(json.dumps(data, indent=2))
        return

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "ts", "model", "project", "tokens_in", "tokens_out", "cost_usd", "surface"])
    for r in recs:
        w.writerow(
            [
                r.id,
                r.timestamp,
                r.model,
                r.project,
                r.prompt_tokens,
                r.completion_tokens,
                r.cost_usd,
                r.surface,
            ]
        )
    click.echo(buf.getvalue(), nl=False)


def _claude_mcp_json_path() -> Path:
    if platform.system() == "Windows":
        base = os.environ.get("APPDATA")
        if not base:
            return Path.home() / "Claude" / "mcp.json"
        return Path(base) / "Claude" / "mcp.json"
    return Path.home() / ".config" / "claude" / "mcp.json"


def _configure_claude_mcp_json(*, dry_run: bool) -> None:
    path = _claude_mcp_json_path()
    entry = {"prompt-budget-guard": {"command": "pbg", "args": ["serve"]}}
    if dry_run:
        console.print(f"Would ensure MCP config at [cyan]{path}[/cyan]")
        console.print(f"Would set entry: {json.dumps(entry, indent=2)}")
        console.print("[green]MCP configured. Restart Claude Code.[/green] (dry-run)")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
        except json.JSONDecodeError:
            console.print(f"[yellow]Replacing invalid JSON at {path}[/yellow]")
    servers_raw = data.get("mcpServers")
    if isinstance(servers_raw, dict):
        servers = servers_raw
    else:
        servers = {}
        data["mcpServers"] = servers
    servers["prompt-budget-guard"] = {"command": "pbg", "args": ["serve"]}
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    console.print(f"Wrote MCP server entry to [cyan]{path}[/cyan]")
    console.print(
        "[green]MCP configured. Restart Claude Code.[/green]\n"
        "Available tools: estimate_tokens, pack_context, compress_prompt, "
        "get_spend_summary, check_budget, log_usage, suggest_model, "
        "get_cache_hints, [bold]read_session[/bold] (live JSONL session stats)."
    )


def _find_vscode_cli() -> str | None:
    for name in ("code", "code-insiders"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _install_vscode_extension_from_vsix(*, dry_run: bool) -> None:
    vsix = _repo_root() / "vscode-extension" / "prompt-budget-guard.vsix"
    cli = _find_vscode_cli()
    if not cli:
        msg = "[yellow]VS Code CLI not found. Install the `code` shell command.[/yellow]"
        console.print(msg)
        return
    if not vsix.is_file():
        console.print(
            "[yellow]Extension VSIX not found at[/yellow] "
            f"[cyan]{vsix}[/cyan].\n"
            "Build it from the repo root:\n"
            "  cd vscode-extension && npm ci && npm run package\n"
            "Then re-run: [bold]pbg install --vscode[/bold]",
        )
        return
    cmd = [cli, "--install-extension", str(vsix)]
    if dry_run:
        console.print("Would run: " + " ".join(cmd))
        return
    subprocess.check_call(cmd)
    console.print(f"Installed extension from [cyan]{vsix}[/cyan]")


@main.command("install")
@click.option(
    "--claude-code",
    is_flag=True,
    help="Configure Claude Code MCP (mcp.json) for `pbg serve`.",
)
@click.option(
    "--vscode",
    "vscode_ext",
    is_flag=True,
    help="Install the VSIX via the code / code-insiders CLI when available.",
)
@click.option("--all", "install_all", is_flag=True, help="Configure Claude MCP and install VSIX.")
@click.option("--dry-run", is_flag=True, help="Print actions without writing files or installing.")
def install_cmd(
    claude_code: bool,
    vscode_ext: bool,
    install_all: bool,
    dry_run: bool,
) -> None:
    """Install Python deps for pbg; optionally wire Claude MCP and VS Code."""
    do_mcp = install_all or claude_code
    do_vs = install_all or vscode_ext

    pkgs = ["anthropic", "tiktoken", "fastmcp", "rich", "click"]
    cmd = [sys.executable, "-m", "pip", "install", *pkgs]
    if dry_run:
        console.print("[dim]Would run:[/dim] " + " ".join(cmd))
    else:
        subprocess.check_call(cmd)
    core_dir = _repo_root() / "core"
    if (core_dir / "pyproject.toml").is_file():
        ed = [sys.executable, "-m", "pip", "install", "-e", str(core_dir)]
        if dry_run:
            console.print("[dim]Would run:[/dim] " + " ".join(ed))
        else:
            subprocess.check_call(ed)
    mcp_dir = _repo_root() / "mcp"
    if (mcp_dir / "pyproject.toml").is_file():
        em = [sys.executable, "-m", "pip", "install", "-e", str(mcp_dir)]
        if dry_run:
            console.print("[dim]Would run:[/dim] " + " ".join(em))
        else:
            subprocess.check_call(em)

    if do_mcp:
        _configure_claude_mcp_json(dry_run=dry_run)

    if do_vs:
        _install_vscode_extension_from_vsix(dry_run=dry_run)


@main.command("serve")
@click.option("--port", default=3000, show_default=True)
def serve_cmd(port: int) -> None:
    """Start the MCP HTTP server (pbg-mcp)."""
    try:
        from pbg_mcp.mcp_server import serve
    except ImportError:
        raise click.ClickException(
            "Install pbg-mcp: pip install -e ./mcp (with prompt-budget-guard installed)."
        ) from None
    serve(host="0.0.0.0", port=port)


_WRAP_MARKER_PATH: Final[Path] = Path.home() / ".cache" / "prompt-budget-guard" / ".wrap-first-use"

_FAMILY_MODELS: Final[dict[str, str]] = {
    "haiku": "claude-haiku-4-5",
    "sonnet": "claude-sonnet-4-6",
    "opus": "claude-opus-4-6",
}


def _cheapest_option(token_count: int) -> tuple[str, float, str]:
    """Return ``(family, cost_usd, model_id)`` for the cheapest Claude family."""
    from prompt_budget_guard.estimator import get_pricing

    pricing = get_pricing()
    best_family = "haiku"
    best_cost = float("inf")
    best_model = _FAMILY_MODELS["haiku"]
    for family, model_id in _FAMILY_MODELS.items():
        costs = pricing.get(family) or pricing.get(model_id)
        if costs is None:
            continue
        cost = (token_count / 1_000_000) * costs["in"]
        if cost < best_cost:
            best_cost = cost
            best_family = family
            best_model = model_id
    return best_family, best_cost, best_model


def _print_alias_hint() -> None:
    """Print a shell alias suggestion on first use, then create a marker file."""
    marker = _WRAP_MARKER_PATH
    if marker.exists():
        return
    err_console.print(
        Panel.fit(
            "[cyan]Add to ~/.zshrc:[/cyan]  alias claude='pbg wrap -- claude'",
            title="[bold]Shell alias suggestion[/bold]",
            border_style="dim",
        ),
    )
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    except OSError:
        pass


@main.command(
    "wrap",
    context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
)
@click.option("--budget", type=int, default=None, help="Hard token budget cap.")
@click.option(
    "--model",
    type=click.Choice(["haiku", "sonnet", "opus"]),
    default=None,
    help="Override the model family (default: inferred from claude args).",
)
@click.option("--force", is_flag=True, help="Override budget, proceed anyway (logged as forced).")
@click.argument("claude_args", nargs=-1, type=click.UNPROCESSED)
def wrap_cmd(
    budget: int | None,
    model: str | None,
    force: bool,
    claude_args: tuple[str, ...],
) -> None:
    """Pre-send budget-aware wrapper for the claude CLI.

    \b
    Usage:
      pbg wrap [--budget 8000] [--model sonnet] [--force] \\
        -- claude -p "prompt" --system-prompt "..."
      pbg wrap -- claude --resume session_id
    """
    from prompt_budget_guard.exceptions import BudgetExceededError
    from prompt_budget_guard.interceptor import ClaudeInterceptor

    args = list(claude_args)
    if not args:
        raise click.UsageError(
            "Provide claude command after '--'.\nExample: pbg wrap -- claude -p \"your prompt\""
        )

    claude_exe = args[0]
    pass_args = args[1:]

    if model:
        fam = _resolve_model(model)
        model_id = MODEL_IDS[fam]
        has_model_flag = any(a in ("--model", "-m") or a.startswith("--model=") for a in pass_args)
        if not has_model_flag:
            pass_args = ["--model", model_id, *pass_args]

    _print_alias_hint()

    tracker = _tracker()
    interceptor = ClaudeInterceptor(tracker=tracker, claude_executable=claude_exe)

    try:
        result = interceptor.wrap_call(
            pass_args,
            budget_tokens=budget,
            stream_stdout=True,
        )
    except BudgetExceededError as exc:
        est = exc.estimate
        err_console.print(
            f"[bold red]Budget exceeded:[/bold red] "
            f"{est.token_count} tokens > {exc.budget} limit. "
            f"Estimated cost: ${est.cost_usd:.4f}",
        )

        family, cheap_cost, _mid = _cheapest_option(est.token_count)
        err_console.print(
            f"[bold green]Cheapest option:[/bold green] "
            f"{family.title()} at ${cheap_cost:.4f} ({est.token_count} tokens)",
        )

        if force:
            err_console.print(
                "[yellow]--force active: proceeding anyway.[/yellow]",
            )
            result = interceptor.wrap_call(
                pass_args,
                budget_tokens=None,
                stream_stdout=True,
            )
            tracker.update_record(
                tracker.get_records(limit=1)[0].id,
                metadata={"status": "complete", "interceptor": "claude", "forced": True},
            )
        else:
            raise SystemExit(1) from None

    model_family = "unknown"
    for fam_name, fam_id in MODEL_IDS.items():
        if fam_id == result.estimate.model:
            model_family = fam_name
            break

    project = os.environ.get("PBG_PROJECT", "default")
    sys.stderr.write(
        f"[pbg] ${result.cost_usd:.4f} | "
        f"{result.estimate.token_count} in + "
        f"{result.actual_tokens - result.estimate.token_count} out | "
        f"{model_family} | project: {project}\n"
    )


@main.command("version")
def version_cmd() -> None:
    """Print pbg and library versions."""
    console.print(f"pbg 0.2.0  |  prompt-budget-guard {core_version}")


if __name__ == "__main__":
    main()
