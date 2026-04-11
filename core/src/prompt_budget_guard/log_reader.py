"""Read Claude Code / Claude Desktop JSONL session logs and import into :class:`UsageTracker`."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from prompt_budget_guard.estimator import get_pricing
from prompt_budget_guard.tracker import Surface, UsageTracker

_CACHE_READ_INPUT_MULT = 0.10
_CACHE_CREATION_INPUT_MULT = 1.25


def _resolve_model_costs(model: str) -> tuple[float, float] | None:
    pricing = get_pricing()
    costs = pricing.get(model)
    if costs is None:
        lower = model.lower()
        for fam in ("haiku", "sonnet", "opus"):
            if fam in lower and fam in pricing:
                costs = pricing[fam]
                break
    if costs is None and "gpt-4o" in model.lower():
        costs = pricing.get("gpt-4o")
    if costs is None:
        return None
    return float(costs["in"]), float(costs["out"])


def _line_cost_usd(
    model: str,
    input_tokens: int,
    cache_creation_input_tokens: int,
    cache_read_input_tokens: int,
    output_tokens: int,
) -> float:
    rates = _resolve_model_costs(model)
    if rates is None:
        return 0.0
    inp_per_m, out_per_m = rates
    billed_in = (
        input_tokens * inp_per_m
        + cache_read_input_tokens * inp_per_m * _CACHE_READ_INPUT_MULT
        + cache_creation_input_tokens * inp_per_m * _CACHE_CREATION_INPUT_MULT
    ) / 1_000_000
    billed_out = (output_tokens * out_per_m) / 1_000_000
    return round(billed_in + billed_out, 8)


@dataclass(frozen=True, slots=True)
class SessionMeta:
    """A discovered ``*.jsonl`` session file under Claude project dirs."""

    path: Path
    project_name: str
    session_id: str
    last_modified: float


@dataclass
class SessionStats:
    """Aggregated token and cost stats for one session file (or a chunk of lines)."""

    total_in: int
    total_out: int
    cache_hits: int
    cache_misses: int
    cost_usd: float
    model_breakdown: dict[str, dict[str, float]] = field(default_factory=dict)
    duration_minutes: float = 0.0


def _default_roots() -> tuple[Path, Path]:
    home = Path.home()
    return (
        home / ".claude" / "projects",
        home / ".config" / "claude" / "projects",
    )


def find_sessions(
    *,
    roots: tuple[Path, Path] | None = None,
) -> list[SessionMeta]:
    """Scan ``~/.claude/projects/**/*.jsonl`` and ``~/.config/claude/projects/**/*.jsonl``."""
    r = roots or _default_roots()
    seen: set[Path] = set()
    out: list[SessionMeta] = []
    for root in r:
        root = root.expanduser()
        if not root.is_dir():
            continue
        for path in root.rglob("*.jsonl"):
            try:
                rp = path.resolve()
            except OSError:
                rp = path
            if rp in seen:
                continue
            seen.add(rp)
            try:
                st = rp.stat()
                mtime = st.st_mtime
            except OSError:
                continue
            out.append(
                SessionMeta(
                    path=rp,
                    project_name=rp.parent.name,
                    session_id=rp.stem,
                    last_modified=mtime,
                ),
            )
    out.sort(key=lambda s: s.last_modified, reverse=True)
    return out


def _parse_iso_ts(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return datetime.fromtimestamp(float(raw), tz=UTC)
    s = str(raw).strip()
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _extract_usage_fields(msg: dict[str, Any]) -> dict[str, Any] | None:
    usage = msg.get("usage")
    src: dict[str, Any] = usage if isinstance(usage, dict) else msg
    keys = (
        "input_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
        "output_tokens",
    )
    if not any(k in src for k in keys):
        return None
    return {
        "input_tokens": int(src.get("input_tokens") or 0),
        "cache_creation_input_tokens": int(src.get("cache_creation_input_tokens") or 0),
        "cache_read_input_tokens": int(src.get("cache_read_input_tokens") or 0),
        "output_tokens": int(src.get("output_tokens") or 0),
        "model": str(src.get("model") or msg.get("model") or "claude-sonnet-4-6"),
        "timestamp": src.get("timestamp") or msg.get("timestamp"),
        "role": str(msg.get("role") or src.get("role") or "unknown"),
    }


def _parse_jsonl_lines(lines: Iterable[str]) -> SessionStats:
    total_in = 0
    total_out = 0
    cache_hits = 0
    cache_misses = 0
    cost_total = 0.0
    by_model: dict[str, dict[str, float]] = defaultdict(
        lambda: {"tokens_in": 0.0, "tokens_out": 0.0, "cost_usd": 0.0},
    )
    times: list[datetime] = []

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("type") == "summary":
            continue
        msg = obj.get("message")
        if not isinstance(msg, dict):
            continue
        fields = _extract_usage_fields(msg)
        if fields is None:
            continue
        it = fields["input_tokens"]
        cc = fields["cache_creation_input_tokens"]
        cr = fields["cache_read_input_tokens"]
        ot = fields["output_tokens"]
        model = fields["model"]
        line_in = it + cc + cr
        total_in += line_in
        total_out += ot
        cache_hits += cr
        cache_misses += it + cc
        c = _line_cost_usd(model, it, cc, cr, ot)
        cost_total += c
        by_model[model]["tokens_in"] += line_in
        by_model[model]["tokens_out"] += ot
        by_model[model]["cost_usd"] += c
        ts = _parse_iso_ts(fields["timestamp"])
        if ts:
            times.append(ts)

    duration = 0.0
    if len(times) >= 2:
        duration = (max(times) - min(times)).total_seconds() / 60.0

    return SessionStats(
        total_in=total_in,
        total_out=total_out,
        cache_hits=cache_hits,
        cache_misses=cache_misses,
        cost_usd=round(cost_total, 8),
        model_breakdown={k: dict(v) for k, v in by_model.items()},
        duration_minutes=round(duration, 4),
    )


def parse_session(path: Path) -> SessionStats:
    """Read JSONL line by line; skip ``type=summary`` and lines without a ``message`` usage."""
    with path.open(encoding="utf-8", errors="replace") as fh:
        return _parse_jsonl_lines(fh)


def _session_prompt_hash(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


def import_sessions_to_tracker(
    tracker: UsageTracker,
    *,
    roots: tuple[Path, Path] | None = None,
    surface: Surface = "cli",
) -> int:
    """One ``usage_log`` row per session; ``prompt_hash`` = SHA-256 of *session_id*."""
    inserted = 0
    for meta in find_sessions(roots=roots):
        ph = _session_prompt_hash(meta.session_id)
        row = tracker._conn.execute(
            "SELECT 1 FROM usage_log WHERE prompt_hash = ? LIMIT 1",
            (ph,),
        ).fetchone()
        if row:
            continue
        stats = parse_session(meta.path)
        if stats.total_in == 0 and stats.total_out == 0:
            continue
        try:
            mtime = datetime.fromtimestamp(meta.last_modified, tz=UTC)
        except OSError:
            mtime = datetime.now(tz=UTC)
        dominant = "claude-sonnet-4-6"
        if stats.model_breakdown:
            dominant = max(
                stats.model_breakdown.items(),
                key=lambda x: x[1]["tokens_in"] + x[1]["tokens_out"],
            )[0]
        tracker.record(
            model=dominant,
            prompt_tokens=stats.total_in,
            completion_tokens=stats.total_out,
            project=meta.project_name,
            surface=surface,
            cost_usd=stats.cost_usd,
            timestamp=mtime,
            prompt_hash=ph,
            metadata={
                "source": "claude_jsonl",
                "session_id": meta.session_id,
                "path": str(meta.path),
                "cache_hits": stats.cache_hits,
                "cache_misses": stats.cache_misses,
                "duration_minutes": stats.duration_minutes,
                "model_breakdown": stats.model_breakdown,
            },
        )
        inserted += 1
    return inserted


class ClaudeLogReader:
    """Discover Claude JSONL sessions, parse them, optionally tail, and import into SQLite."""

    def __init__(self, *, roots: tuple[Path, Path] | None = None) -> None:
        self._roots = roots
        self._stop = threading.Event()
        self._observer: Any = None

    def find_sessions(self) -> list[SessionMeta]:
        return find_sessions(roots=self._roots)

    def parse_session(self, path: Path) -> SessionStats:
        return parse_session(path)

    def watch_session(
        self,
        path: Path,
        callback: Callable[[SessionStats], None],
        *,
        debounce_ms: int = 200,
    ) -> None:
        """Tail *path* with watchdog; debounce then parse **new** lines as a delta.

        Blocks until :meth:`stop` is called (run in a daemon thread in apps).
        """
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError as exc:
            msg = "watch_session requires 'watchdog': pip install watchdog"
            raise ImportError(msg) from exc

        path = path.expanduser().resolve()
        self._stop.clear()

        state: dict[str, Any] = {
            "last_size": path.stat().st_size if path.is_file() else 0,
            "timer": None,
        }
        lock = threading.Lock()
        pending: list[str] = []

        def flush() -> None:
            with lock:
                lines = pending[:]
                pending.clear()
                t = state.get("timer")
                state["timer"] = None
            if t is not None:
                t.cancel()
            if not lines:
                return
            delta = _parse_jsonl_lines(lines)
            if delta.total_in or delta.total_out or delta.cost_usd:
                callback(delta)

        def schedule_flush() -> None:
            with lock:
                old = state.get("timer")
                if old is not None:
                    old.cancel()

                def _run() -> None:
                    flush()

                timer = threading.Timer(debounce_ms / 1000.0, _run)
                timer.daemon = True
                state["timer"] = timer
                timer.start()

        class _Handler(FileSystemEventHandler):
            def on_modified(self, event: Any) -> None:
                if getattr(event, "is_directory", False):
                    return
                try:
                    ep = Path(str(event.src_path)).resolve()
                except OSError:
                    return
                if ep != path:
                    return
                try:
                    sz = path.stat().st_size
                except OSError:
                    return
                last = state["last_size"]
                if sz <= last:
                    return
                try:
                    with path.open(encoding="utf-8", errors="replace") as fh:
                        fh.seek(last)
                        chunk = fh.read()
                except OSError:
                    return
                state["last_size"] = sz
                with lock:
                    for raw in chunk.splitlines():
                        s = raw.strip()
                        if s:
                            pending.append(s)
                schedule_flush()

        observer = Observer()
        observer.schedule(_Handler(), str(path.parent), recursive=False)
        observer.start()
        self._observer = observer
        try:
            while not self._stop.wait(0.25):
                pass
        finally:
            observer.stop()
            observer.join(timeout=5)
            with lock:
                t = state.get("timer")
                if t is not None:
                    t.cancel()
                    state["timer"] = None
            flush()

    def stop(self) -> None:
        """Stop the :meth:`watch_session` wait loop."""
        self._stop.set()

    def import_to_tracker(self, tracker: UsageTracker) -> int:
        return import_sessions_to_tracker(tracker, roots=self._roots)
