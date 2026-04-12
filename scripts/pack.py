#!/usr/bin/env python3
"""Standalone file bin-packer — scores source files and packs them into a token budget.

Expands directories, scores files against an optional query using TF-IDF,
then greedily includes files in relevance order until the token budget is
exhausted. No dependencies beyond tiktoken.

Usage:
    python pack.py src/ --budget 8000 --query "auth bug"
    python pack.py file1.py file2.ts README.md --budget 4000
    python pack.py src/ --budget 8000 --pin config.py
    python pack.py src/ --budget 8000 --pin config.py --pin routes.py
"""

from __future__ import annotations

import argparse
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

# ---------------------------------------------------------------------------
# Auto-install tiktoken if missing
# ---------------------------------------------------------------------------

try:
    import tiktoken  # type: ignore[import]
except ImportError:
    print("tiktoken not found — installing...", file=sys.stderr)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "tiktoken", "-q"])
    import tiktoken  # type: ignore[import]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Directories to skip entirely during recursive expansion
_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        "__pycache__",
        ".hg",
        ".svn",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        ".venv",
        "venv",
        "dist",
        "build",
    }
)

# Max file size to read (files larger than this are silently skipped)
_MAX_FILE_BYTES = 1_048_576  # 1 MiB

# Score bonus when a query term appears in the file's path
_PATH_BONUS = 0.5

# Code symbols (function/class names) are weighted this many extra times in TF
_SYMBOL_WEIGHT = 3

# Fallback chars-per-token when tiktoken encoding data is unavailable
_CHARS_PER_TOKEN = 4.0

# ---------------------------------------------------------------------------
# Lazy tiktoken encoder (warns once on fallback, silent thereafter)
# ---------------------------------------------------------------------------

_enc: tiktoken.Encoding | None = None
_enc_tried = False


def _get_encoder() -> tiktoken.Encoding | None:
    global _enc, _enc_tried
    if _enc_tried:
        return _enc
    _enc_tried = True
    try:
        _enc = tiktoken.get_encoding("cl100k_base")
    except Exception:
        print(
            f"[warn] tiktoken encoding unavailable;"
            f" using ~{_CHARS_PER_TOKEN:.0f} chars/token approximation.",
            file=sys.stderr,
        )
    return _enc


def count_tokens(text: str) -> int:
    """Token count via tiktoken cl100k_base; falls back to char-ratio heuristic."""
    enc = _get_encoder()
    if enc is None:
        return max(1, round(len(text) / _CHARS_PER_TOKEN))
    return len(enc.encode(text))


# ---------------------------------------------------------------------------
# File expansion
# ---------------------------------------------------------------------------


def _should_skip(rel: Path) -> bool:
    """True if any path component is in the skip-dir set or is a lock file."""
    for part in rel.parts:
        if part in _SKIP_DIRS:
            return True
        if part.endswith(".lock"):
            return True
    return False


def expand_inputs(inputs: list[str]) -> list[Path]:
    """Expand directories to individual files; keep explicit file args as-is.

    Returns absolute, deduplicated paths in a deterministic order
    (directories are walked alphabetically).
    """
    result: list[Path] = []
    seen: set[Path] = set()

    for inp in inputs:
        p = Path(inp).resolve()
        if p.is_dir():
            for child in sorted(p.rglob("*")):
                if not child.is_file():
                    continue
                try:
                    rel = child.relative_to(p)
                except ValueError:
                    continue
                if _should_skip(rel):
                    continue
                if child not in seen:
                    seen.add(child)
                    result.append(child)
        elif p.is_file():
            if p not in seen:
                seen.add(p)
                result.append(p)
        else:
            print(f"[warn] {inp!r}: not a file or directory — skipped", file=sys.stderr)

    return result


# ---------------------------------------------------------------------------
# File reading
# ---------------------------------------------------------------------------


def read_file(path: Path) -> str:
    """Read *path* as UTF-8 text. Returns empty string on error or oversized files."""
    try:
        if path.stat().st_size > _MAX_FILE_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# ---------------------------------------------------------------------------
# TF-IDF relevance scoring
# ---------------------------------------------------------------------------


def _tokenize(text: str) -> list[str]:
    """Lowercase word tokens, minimum length 2."""
    return [t for t in re.split(r"[^a-z0-9_]+", text.lower()) if len(t) >= 2]


def _extract_symbols(path: Path, content: str) -> list[str]:
    """Regex-based code symbol extraction for Python / JS / Go / Rust / Java."""
    symbols: list[str] = []
    for pattern in (
        r"\bdef\s+(\w+)",
        r"\bclass\s+(\w+)",
        r"\bfunc\s+(\w+)",
        r"\bfunction\s+(\w+)",
        r"\bconst\s+(\w+)",
    ):
        symbols.extend(m.lower() for m in re.findall(pattern, content))
    return symbols


def score_files(
    file_data: list[tuple[Path, str]],
    query: str,
) -> dict[Path, float]:
    """TF-IDF score each file against *query*. Returns scores normalised to [0, 1].

    When *query* is empty or has no tokens, all files receive 0.0.
    Code symbols extracted by regex are weighted :data:`_SYMBOL_WEIGHT` times
    in the term-frequency calculation. Query terms appearing in the file path
    receive an additional :data:`_PATH_BONUS` boost.
    """
    if not query.strip():
        return {path: 0.0 for path, _ in file_data}

    query_terms = set(_tokenize(query))
    if not query_terms:
        return {path: 0.0 for path, _ in file_data}

    n_docs = len(file_data)
    if n_docs == 0:
        return {}

    # --- term frequencies (normalised) per document ---
    doc_tfs: list[tuple[Path, dict[str, float]]] = []
    for path, content in file_data:
        tokens = _tokenize(content)
        symbols = _extract_symbols(path, content)

        raw_tf: dict[str, float] = {}
        for t in tokens:
            raw_tf[t] = raw_tf.get(t, 0.0) + 1.0
        for sym in symbols:
            raw_tf[sym] = raw_tf.get(sym, 0.0) + _SYMBOL_WEIGHT

        total = max(sum(raw_tf.values()), 1.0)
        norm_tf = {t: c / total for t, c in raw_tf.items()}
        doc_tfs.append((path, norm_tf))

    # --- document frequency per query term ---
    df: dict[str, int] = {
        t: sum(1 for _, norm_tf in doc_tfs if norm_tf.get(t, 0.0) > 0) for t in query_terms
    }

    # --- smoothed IDF ---
    idf: dict[str, float] = {t: math.log((n_docs + 1) / (df.get(t, 0) + 1)) for t in query_terms}

    # --- raw TF-IDF score with path bonus ---
    raw_scores: dict[Path, float] = {}
    for path, norm_tf in doc_tfs:
        score = sum(norm_tf.get(t, 0.0) * idf[t] for t in query_terms)
        path_str = str(path).lower()
        for t in query_terms:
            if t in path_str:
                score += _PATH_BONUS
        raw_scores[path] = score

    # --- normalise to [0, 1] ---
    max_score = max(raw_scores.values()) if raw_scores else 0.0
    if max_score <= 0.0:
        return dict.fromkeys(raw_scores, 0.0)
    return {p: s / max_score for p, s in raw_scores.items()}


# ---------------------------------------------------------------------------
# Pin resolution
# ---------------------------------------------------------------------------


def resolve_pins(pin_args: list[str], all_files: list[Path]) -> set[Path]:
    """Match *pin_args* (names, partial paths, or exact paths) to *all_files*."""
    pinned: set[Path] = set()
    all_set = set(all_files)

    for pin in pin_args:
        pin_path = Path(pin)
        resolved = pin_path.resolve()

        # 1. Exact absolute match
        if resolved in all_set:
            pinned.add(resolved)
            continue

        # 2. Partial suffix match (e.g. "src/auth.py" matches "/repo/src/auth.py")
        suffix_matches = [f for f in all_files if str(f).endswith(str(pin_path))]
        if len(suffix_matches) == 1:
            pinned.add(suffix_matches[0])
            continue
        if len(suffix_matches) > 1:
            print(
                f"[warn] --pin {pin!r} matches {len(suffix_matches)} files;"
                f" including all: {[str(m) for m in suffix_matches]}",
                file=sys.stderr,
            )
            pinned.update(suffix_matches)
            continue

        # 3. Basename match
        basename_matches = [f for f in all_files if f.name == pin_path.name]
        if len(basename_matches) == 1:
            pinned.add(basename_matches[0])
            continue
        if len(basename_matches) > 1:
            print(
                f"[warn] --pin {pin!r} matches {len(basename_matches)} files by basename;"
                f" including all.",
                file=sys.stderr,
            )
            pinned.update(basename_matches)
            continue

        print(f"[warn] --pin {pin!r} did not match any file", file=sys.stderr)

    return pinned


# ---------------------------------------------------------------------------
# Result data structure
# ---------------------------------------------------------------------------


class FileInfo(NamedTuple):
    path: Path
    tokens: int
    score: float  # normalised [0, 1]
    pinned: bool


# ---------------------------------------------------------------------------
# Output formatting
# ---------------------------------------------------------------------------


def _rel(path: Path, cwd: Path) -> str:
    """Relative path from *cwd*, or absolute if that fails."""
    try:
        return str(path.relative_to(cwd))
    except ValueError:
        return str(path)


def format_output(
    included: list[FileInfo],
    dropped: list[FileInfo],
    budget: int,
    cwd: Path,
) -> str:
    all_info = included + dropped
    if not all_info:
        return "No files found."

    # Compute path column width (dynamic, min 20)
    path_width = max(
        (len(_rel(fi.path, cwd)) for fi in all_info),
        default=20,
    )
    path_width = max(path_width, 20)

    def row(fi: FileInfo) -> str:
        path_str = _rel(fi.path, cwd)
        score_tag = f"[{fi.score:.2f}]"
        tok_tag = f"({fi.tokens:,} tokens)"
        pinned_tag = "  pinned" if fi.pinned else ""
        return f"  {score_tag} {path_str:<{path_width}}  {tok_tag}{pinned_tag}"

    lines: list[str] = []
    total_inc = sum(fi.tokens for fi in included)
    total_drp = sum(fi.tokens for fi in dropped)

    lines.append(f"INCLUDED ({len(included)} files, {total_inc:,} tokens):")
    for fi in included:
        lines.append(row(fi))

    lines.append("")
    lines.append(f"DROPPED ({len(dropped)} files, {total_drp:,} tokens):")
    for fi in dropped:
        lines.append(row(fi))

    lines.append("")
    pct = total_inc / budget * 100 if budget > 0 else 0.0
    lines.append(f"Budget used: {total_inc:,} / {budget:,} tokens ({pct:.1f}%)")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Score and pack source files into a Claude token budget.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  python pack.py src/ --budget 8000 --query "auth bug"
  python pack.py file1.py file2.ts README.md --budget 4000
  python pack.py src/ --budget 8000 --pin config.py
  python pack.py src/ --budget 8000 --pin config.py --pin routes.py
""",
    )
    parser.add_argument("inputs", nargs="+", help="Files or directories to pack")
    parser.add_argument("--budget", "-b", type=int, required=True, help="Maximum token budget")
    parser.add_argument("--query", "-q", default="", help="Relevance query for scoring")
    parser.add_argument(
        "--pin",
        "-p",
        action="append",
        default=[],
        metavar="FILE",
        help="Always include this file (may be repeated)",
    )

    args = parser.parse_args()

    if args.budget <= 0:
        print("Error: --budget must be a positive integer", file=sys.stderr)
        sys.exit(1)

    cwd = Path.cwd()

    # ── 1. Expand inputs to individual files ────────────────────────────────
    all_files = expand_inputs(args.inputs)
    if not all_files:
        print("No files found.", file=sys.stderr)
        sys.exit(1)

    # ── 2. Read content + count tokens for every file ───────────────────────
    file_data: list[tuple[Path, str]] = []
    token_counts: dict[Path, int] = {}
    for path in all_files:
        content = read_file(path)
        file_data.append((path, content))
        token_counts[path] = count_tokens(content) if content else 0

    # ── 3. Score relevance (TF-IDF) ─────────────────────────────────────────
    scores = score_files(file_data, args.query)

    # ── 4. Resolve pinned files ──────────────────────────────────────────────
    pinned_paths = resolve_pins(args.pin, all_files)

    # ── 5. Sort non-pinned files by score descending ─────────────────────────
    non_pinned = [f for f in all_files if f not in pinned_paths]
    non_pinned.sort(key=lambda f: scores.get(f, 0.0), reverse=True)

    # ── 6. Greedy bin-pack (pinned first, then by relevance) ─────────────────
    used_tokens = 0
    included: list[FileInfo] = []
    dropped: list[FileInfo] = []

    # Pinned files are always included, consuming budget first
    for path in (f for f in all_files if f in pinned_paths):
        tokens = token_counts[path]
        used_tokens += tokens
        included.append(
            FileInfo(
                path=path,
                tokens=tokens,
                score=scores.get(path, 0.0),
                pinned=True,
            )
        )

    # Fill remaining budget greedily from relevance-ranked candidates
    for path in non_pinned:
        tokens = token_counts[path]
        if used_tokens + tokens <= args.budget:
            used_tokens += tokens
            included.append(
                FileInfo(
                    path=path,
                    tokens=tokens,
                    score=scores.get(path, 0.0),
                    pinned=False,
                )
            )
        else:
            dropped.append(
                FileInfo(
                    path=path,
                    tokens=tokens,
                    score=scores.get(path, 0.0),
                    pinned=False,
                )
            )

    # ── 7. Print output ──────────────────────────────────────────────────────
    print(format_output(included, dropped, args.budget, cwd))


if __name__ == "__main__":
    main()
