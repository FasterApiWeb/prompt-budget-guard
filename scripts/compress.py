#!/usr/bin/env python3
"""Prompt compressor: strips filler, deduplicates, consolidates lists, trims hedging.

Compression rules (applied in order):
  1. Strip filler phrases  - loaded from references/compression-patterns.md
  2. Deduplicate           - cosine similarity on word vectors; keep shorter sentence
  3. Consolidate lists     - 3+ similar bullets -> one summary sentence
  4. Trim hedging          - "could potentially" -> "can", "might want to consider" -> "should"

Protected regions (never modified):
  • Fenced code blocks  (``` … ```)
  • Inline code         (`…`)
  • URLs               (http/https/www)

Usage:
    python compress.py "your verbose prompt"
    python compress.py --file system_prompt.txt
    python compress.py "verbose prompt" --diff
    python compress.py "verbose prompt" --json

Dependencies: stdlib + tiktoken only.
"""

from __future__ import annotations

import argparse
import collections
import difflib
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# tiktoken (auto-install if missing)
# ---------------------------------------------------------------------------

try:
    import tiktoken
except ImportError:  # pragma: no cover
    import subprocess

    print("tiktoken not found — installing...", file=sys.stderr)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "tiktoken", "-q"])
    import tiktoken  # type: ignore[no-redef]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MODEL_NAME: str = "claude-sonnet-4-6"

# Sonnet 4.6 pricing (USD per 1 million tokens) — mirrors core/pricing.toml
_SONNET_INPUT_PER_1M: float = 3.00
# Anthropic prompt-cache read cost is ~90% cheaper than full input price
_CACHE_READ_PER_1M: float = 0.30  # 10 % of input price
_CACHE_MIN_TOKENS: int = 1_024  # minimum tokens for cache eligibility

_ENCODING: str = "cl100k_base"

# Repository root (scripts/compress.py → one level up)
_SCRIPT_DIR: Path = Path(__file__).resolve().parent
_REPO_ROOT: Path = _SCRIPT_DIR.parent
_DEFAULT_PATTERNS_FILE: Path = _REPO_ROOT / "references" / "compression-patterns.md"

# ---------------------------------------------------------------------------
# Token counting
# ---------------------------------------------------------------------------

_CHARS_PER_TOKEN: float = 4.0  # English-text heuristic when tiktoken is offline

_enc: tiktoken.Encoding | None = None
_enc_available: bool | None = None  # None = not yet probed


def _get_encoding() -> tiktoken.Encoding | None:
    """Return a cached tiktoken Encoding, or ``None`` when offline."""
    global _enc, _enc_available
    if _enc_available is False:
        return None
    if _enc is not None:
        return _enc
    try:
        _enc = tiktoken.get_encoding(_ENCODING)
        _enc_available = True
        return _enc
    except Exception:  # pragma: no cover
        _enc_available = False
        return None


def count_tokens(text: str) -> int:
    """Return the tiktoken token count for *text*.

    Falls back to a character-ratio heuristic (~4 chars/token) when the
    tiktoken encoding data is unavailable (e.g. air-gapped environments).
    """
    enc = _get_encoding()
    if enc is not None:
        return len(enc.encode(text))
    # Offline fallback
    return max(1, round(len(text) / _CHARS_PER_TOKEN))


# ---------------------------------------------------------------------------
# Pricing helpers
# ---------------------------------------------------------------------------


def _usd(tokens: int) -> float:
    """Input cost in USD on Sonnet for *tokens* input tokens."""
    return round(tokens * _SONNET_INPUT_PER_1M / 1_000_000, 8)


def _cache_usd(tokens: int) -> float:
    """Cache-read cost in USD on Sonnet (~10 % of input price)."""
    return round(tokens * _CACHE_READ_PER_1M / 1_000_000, 8)


# ---------------------------------------------------------------------------
# Protected regions - code blocks, inline code, URLs
# ---------------------------------------------------------------------------

_FENCED_CODE_RE: re.Pattern[str] = re.compile(r"```[^\n`]*\n.*?```|```[^`]*```", re.DOTALL)
_INLINE_CODE_RE: re.Pattern[str] = re.compile(r"`[^`\n]+`")
_URL_RE: re.Pattern[str] = re.compile(r"https?://\S+|www\.\S+")


@dataclass
class _Protector:
    """Mask protected regions with opaque placeholders; restore them afterwards."""

    _store: dict[str, str] = field(default_factory=dict)
    _counter: int = field(default=0)

    def _save(self, original: str) -> str:
        key = f"\x00P{self._counter}\x00"
        self._store[key] = original
        self._counter += 1
        return key

    def protect(self, text: str) -> str:
        """Replace fenced code, inline code, and URLs with placeholders."""
        out = _FENCED_CODE_RE.sub(lambda m: self._save(m.group(0)), text)
        out = _INLINE_CODE_RE.sub(lambda m: self._save(m.group(0)), out)
        out = _URL_RE.sub(lambda m: self._save(m.group(0)), out)
        return out

    def restore(self, text: str) -> str:
        """Substitute placeholders back to their original content."""
        for key, val in self._store.items():
            text = text.replace(key, val)
        return text


# ---------------------------------------------------------------------------
# Built-in filler phrase list (fallback when the patterns file is absent)
# ---------------------------------------------------------------------------

_BUILTIN_FILLERS: list[str] = [
    "I would like you to",
    "I would be happy to",
    "I'd be happy to",
    "I'm going to",
    "I just wanted to",
    "I want to make sure that",
    "I want to ensure that",
    "Please note that",
    "Feel free to",
    "Feel free to ask any questions",
    "Let me explain",
    "It is important to",
    "It is important that",
    "It should be noted that",
    "It is worth noting that",
    "You should note that",
    "Please be aware that",
    "Please be advised that",
    "Please keep in mind that",
    "Keep in mind that",
    "As mentioned above",
    "As I mentioned",
    "As noted above",
    "As described above",
    "As previously stated",
    "As you can see",
    "As stated earlier",
    "In order to",
    "In order for",
    "For the purpose of",
    "With the goal of",
    "I hope this helps",
    "I hope that helps",
    "Does that make sense",
    "Let me know if you have any questions",
    "Please let me know if you have any questions",
    "Don't hesitate to ask",
    "Basically",
    "Essentially",
    "Simply put",
    "To be honest",
    "Honestly",
    "Frankly",
    "To put it simply",
]


# ---------------------------------------------------------------------------
# Rule 1: Load filler patterns from Markdown file
# ---------------------------------------------------------------------------


def load_filler_patterns(path: Path | None = None) -> list[str]:
    """Load filler phrases from a Markdown patterns file.

    Parses lines matching ``- "quoted phrase"`` or ``* "quoted phrase"``.
    Unquoted bullet lines with at least two words are also captured.
    Falls back to the built-in list when the file is missing or empty.

    Args:
        path: Path to the Markdown patterns file.  Defaults to
              ``<repo>/references/compression-patterns.md``.

    Returns:
        List of filler phrase strings.
    """
    target = path or _DEFAULT_PATTERNS_FILE
    if not target.is_file():
        return list(_BUILTIN_FILLERS)

    raw = target.read_text(encoding="utf-8")
    phrases: list[str] = []
    for line in raw.splitlines():
        # Quoted form:  - "phrase text"
        m = re.match(r'^\s*[-*]\s+"([^"]+)"', line)
        if m:
            phrases.append(m.group(1))
            continue
        # Unquoted form: - bare phrase text  (skip headings and single words)
        m2 = re.match(r"^\s*[-*]\s+(.+)", line)
        if m2:
            candidate = m2.group(1).strip().rstrip(".")
            if candidate and not candidate.startswith("#") and " " in candidate:
                phrases.append(candidate)

    return phrases if phrases else list(_BUILTIN_FILLERS)


# ---------------------------------------------------------------------------
# Rule 1 impl: Strip filler phrases
# ---------------------------------------------------------------------------


def strip_filler(text: str, patterns: list[str]) -> str:
    """Remove filler phrases from *text* (case-insensitive, longest first).

    After removal, stray punctuation and extra whitespace are normalised.

    Args:
        text: Input text.
        patterns: Ordered list of filler phrases to remove.

    Returns:
        Text with filler phrases replaced by a single space (then trimmed).
    """
    result = text
    # Process longest patterns first to avoid partial-phrase collisions
    for phrase in sorted(patterns, key=len, reverse=True):
        escaped = re.escape(phrase)
        # Match the phrase followed by optional trailing comma/colon and whitespace
        result = re.sub(
            r"(?i)" + escaped + r"[,:]?\s*",
            " ",
            result,
        )
    # Normalise whitespace artefacts
    result = re.sub(r"[ \t]{2,}", " ", result)
    result = re.sub(r"\n[ \t]+", "\n", result)
    result = re.sub(r" +\.", ".", result)
    result = re.sub(r" +,", ",", result)
    return result.strip()


# ---------------------------------------------------------------------------
# Rule 2: Deduplicate similar sentences
# ---------------------------------------------------------------------------


def _word_vector(text: str) -> collections.Counter[str]:
    """Build a word-frequency bag-of-words for *text*."""
    return collections.Counter(re.findall(r"\b\w+\b", text.lower()))


def _cosine_similarity(
    a: collections.Counter[str],
    b: collections.Counter[str],
) -> float:
    """Cosine similarity between two word-frequency vectors.

    Args:
        a: First bag-of-words vector.
        b: Second bag-of-words vector.

    Returns:
        Float in ``[0.0, 1.0]``.  Returns ``0.0`` for empty vectors.
    """
    if not a or not b:
        return 0.0
    dot = sum(a[w] * b[w] for w in a if w in b)
    norm_a = math.sqrt(sum(v * v for v in a.values()))
    norm_b = math.sqrt(sum(v * v for v in b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def deduplicate(text: str, *, threshold: float = 0.85) -> str:
    """Remove semantically similar sentences, keeping the shorter version.

    Uses cosine similarity on word-frequency vectors.  Falls back to exact
    duplicate-line removal when the text cannot be split into sentences.

    Args:
        text: Input text.
        threshold: Cosine-similarity cutoff above which two sentences are
                   considered duplicates.  Default ``0.85``.

    Returns:
        De-duplicated text.
    """
    _sent_re = re.compile(r"(?<=[.!?])\s+")
    sentences = _sent_re.split(text.strip())

    if len(sentences) <= 1:
        # Fallback: exact duplicate line removal
        seen: set[str] = set()
        result_lines: list[str] = []
        for line in text.splitlines():
            norm = line.strip()
            if norm and norm in seen:
                continue
            seen.add(norm)
            result_lines.append(line)
        return "\n".join(result_lines)

    vectors = [_word_vector(s) for s in sentences]
    kept = [True] * len(sentences)

    for i in range(len(sentences)):
        if not kept[i]:
            continue
        for j in range(i + 1, len(sentences)):
            if not kept[j]:
                continue
            if _cosine_similarity(vectors[i], vectors[j]) >= threshold:
                # Keep the shorter sentence
                if len(sentences[i]) <= len(sentences[j]):
                    kept[j] = False
                else:
                    kept[i] = False
                    break  # i is gone; move to next i

    return " ".join(s for s, keep in zip(sentences, kept, strict=False) if keep)


# ---------------------------------------------------------------------------
# Rule 3: Consolidate similar bullet lists
# ---------------------------------------------------------------------------

_BULLET_RE: re.Pattern[str] = re.compile(r"^\s*[-*•]\s+(.+)")


def consolidate_lists(text: str, *, sim_threshold: float = 0.70) -> str:
    """Merge 3+ bullet points with high semantic similarity into one sentence.

    When the average pairwise cosine similarity of a bullet group meets or
    exceeds *sim_threshold*, the group is collapsed to a single sentence
    naming the shortest bullet and a count of the remaining items.

    Args:
        text: Input text.
        sim_threshold: Similarity cutoff for treating bullets as redundant.

    Returns:
        Text with consolidated bullet groups.
    """
    lines = text.splitlines()
    result: list[str] = []
    i = 0

    while i < len(lines):
        m = _BULLET_RE.match(lines[i])
        if not m:
            result.append(lines[i])
            i += 1
            continue

        # Collect consecutive bullet items
        bullets: list[str] = []
        while i < len(lines):
            bm = _BULLET_RE.match(lines[i])
            if bm:
                bullets.append(bm.group(1).strip())
                i += 1
            else:
                break

        if len(bullets) < 3:
            for b in bullets:
                result.append(f"- {b}")
            continue

        # Average pairwise cosine similarity
        vecs = [_word_vector(b) for b in bullets]
        total_sim = 0.0
        pairs = 0
        for x in range(len(vecs)):
            for y in range(x + 1, len(vecs)):
                total_sim += _cosine_similarity(vecs[x], vecs[y])
                pairs += 1
        avg_sim = total_sim / pairs if pairs else 0.0

        if avg_sim >= sim_threshold:
            shortest = min(bullets, key=len)
            result.append(f"Covers: {shortest}, and {len(bullets) - 1} related items.")
        else:
            for b in bullets:
                result.append(f"- {b}")

    return "\n".join(result)


# ---------------------------------------------------------------------------
# Rule 4: Trim hedging language
# ---------------------------------------------------------------------------

_HEDGING_REPLACEMENTS: list[tuple[str, str]] = [
    (r"might want to consider", "should"),
    (r"could potentially", "can"),
    (r"may want to consider", "should"),
    (r"it might be worth", "consider"),
    (r"you might want to", "you should"),
    (r"you could potentially", "you can"),
    (r"might be able to", "can"),
    (r"may be able to", "can"),
    (r"\bperhaps\b", ""),
    (r"\bmaybe\b", ""),
    (r"\bsomewhat\b", ""),
    (r"\bkind of\b", ""),
    (r"\bsort of\b", ""),
    (r"\ba little bit\b", ""),
    (r"\ba bit\b", ""),
]


def trim_hedging(text: str) -> str:
    """Replace hedging phrases with more direct equivalents.

    Applies the replacements in :data:`_HEDGING_REPLACEMENTS` (longest first
    to avoid partial overlaps) and cleans up any resulting whitespace.

    Args:
        text: Input text.

    Returns:
        Text with hedging language removed or replaced.
    """
    result = text
    for pattern, replacement in _HEDGING_REPLACEMENTS:
        result = re.sub(pattern, replacement, result, flags=re.IGNORECASE)
    result = re.sub(r"[ \t]{2,}", " ", result)
    result = re.sub(r" +\.", ".", result)
    result = re.sub(r" +,", ",", result)
    return result


# ---------------------------------------------------------------------------
# CompressResult
# ---------------------------------------------------------------------------


@dataclass
class CompressResult:
    """Output of :func:`compress`."""

    original: str
    """The original unmodified input text."""

    compressed: str
    """The compressed output text."""

    original_tokens: int
    """Tiktoken token count of :attr:`original`."""

    compressed_tokens: int
    """Tiktoken token count of :attr:`compressed`."""

    @property
    def tokens_saved(self) -> int:
        """Absolute number of tokens removed (never negative)."""
        return max(0, self.original_tokens - self.compressed_tokens)

    @property
    def savings_pct(self) -> float:
        """Percentage of tokens removed (0-100)."""
        if self.original_tokens == 0:
            return 0.0
        return round(self.tokens_saved / self.original_tokens * 100, 1)

    @property
    def original_cost(self) -> float:
        """Sonnet input cost (USD) for the original token count."""
        return _usd(self.original_tokens)

    @property
    def compressed_cost(self) -> float:
        """Sonnet input cost (USD) for the compressed token count."""
        return _usd(self.compressed_tokens)

    @property
    def cost_saved(self) -> float:
        """Dollar savings from compression."""
        return round(self.original_cost - self.compressed_cost, 8)


# ---------------------------------------------------------------------------
# Main compression pipeline
# ---------------------------------------------------------------------------


def compress(text: str, patterns: list[str] | None = None) -> CompressResult:
    """Apply all four compression rules to *text*.

    Processing order:
      1. :func:`strip_filler` - remove filler phrases
      2. :func:`deduplicate` - drop semantically similar sentences
      3. :func:`consolidate_lists` - merge similar bullet groups
      4. :func:`trim_hedging` - replace hedging with direct language

    Code blocks, inline code, and URLs are protected throughout.

    Args:
        text: Prompt text to compress.
        patterns: Filler phrases to use for Rule 1.  Loaded from the default
                  patterns file when *patterns* is ``None``.

    Returns:
        :class:`CompressResult` with original and compressed text plus metrics.
    """
    if patterns is None:
        patterns = load_filler_patterns()

    original_tokens = count_tokens(text)
    protector = _Protector()
    working = protector.protect(text)

    working = strip_filler(working, patterns)
    working = deduplicate(working)
    working = consolidate_lists(working)
    working = trim_hedging(working)

    compressed = protector.restore(working)
    compressed_tokens = count_tokens(compressed)

    return CompressResult(
        original=text,
        compressed=compressed,
        original_tokens=original_tokens,
        compressed_tokens=compressed_tokens,
    )


# ---------------------------------------------------------------------------
# Output formatters
# ---------------------------------------------------------------------------


def format_output(result: CompressResult) -> str:
    """Human-readable summary with token counts, costs, and an optional cache hint.

    Example output::

        Original:    2,847 tokens  $0.00854 on Sonnet
        Compressed:  1,241 tokens  $0.00372 on Sonnet
        Savings:     1,606 tokens  56.4%   $0.00482

        Cache hint: first 1,024 tokens eligible for caching
        Saves additional ~90% on repeat calls: $0.00037 vs $0.00372

    Args:
        result: Compression outcome.

    Returns:
        Formatted string.
    """
    orig_cost = f"${result.original_cost:.5f}"
    comp_cost = f"${result.compressed_cost:.5f}"
    saved_cost = f"${result.cost_saved:.5f}"

    lines = [
        f"Original:    {result.original_tokens:,} tokens  {orig_cost} on Sonnet",
        f"Compressed:  {result.compressed_tokens:,} tokens  {comp_cost} on Sonnet",
        f"Savings:     {result.tokens_saved:,} tokens  {result.savings_pct}%   {saved_cost}",
    ]

    if result.compressed_tokens >= _CACHE_MIN_TOKENS:
        cached = _cache_usd(result.compressed_tokens)
        lines.append(f"\nCache hint: first {_CACHE_MIN_TOKENS:,} tokens eligible for caching")
        lines.append(f"Saves additional ~90% on repeat calls: ${cached:.5f} vs {comp_cost}")

    return "\n".join(lines)


def format_json(result: CompressResult) -> str:
    """Machine-readable JSON with all metrics and the compressed text.

    Args:
        result: Compression outcome.

    Returns:
        JSON string (pretty-printed, 2-space indent).
    """
    data: dict[str, Any] = {
        "model": MODEL_NAME,
        "original_tokens": result.original_tokens,
        "compressed_tokens": result.compressed_tokens,
        "tokens_saved": result.tokens_saved,
        "savings_pct": result.savings_pct,
        "original_cost_usd": result.original_cost,
        "compressed_cost_usd": result.compressed_cost,
        "cost_saved_usd": result.cost_saved,
        "compressed": result.compressed,
    }
    if result.compressed_tokens >= _CACHE_MIN_TOKENS:
        data["cache_hint"] = {
            "eligible_tokens": _CACHE_MIN_TOKENS,
            "cache_read_cost_usd": _cache_usd(result.compressed_tokens),
        }
    return json.dumps(data, indent=2)


def format_diff(result: CompressResult) -> str:
    """Unified diff showing changes between original and compressed text.

    Args:
        result: Compression outcome.

    Returns:
        Unified diff string, or ``"(no changes)\\n"`` when identical.
    """
    orig_lines = result.original.splitlines(keepends=True)
    comp_lines = result.compressed.splitlines(keepends=True)
    diff = list(
        difflib.unified_diff(
            orig_lines,
            comp_lines,
            fromfile="original",
            tofile="compressed",
        )
    )
    return "".join(diff) if diff else "(no changes)\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Argument list (defaults to ``sys.argv[1:]`` when ``None``).

    Returns:
        Exit code - ``0`` on success, ``1`` on error.
    """
    parser = argparse.ArgumentParser(
        prog="compress.py",
        description=(
            "Compress a prompt by stripping filler phrases, deduplicating sentences, "
            "consolidating similar bullet lists, and replacing hedging language."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            '  python compress.py "Please note that you should use Python in order to"\n'
            "  python compress.py --file system_prompt.txt\n"
            '  python compress.py "verbose prompt" --diff\n'
            '  python compress.py "verbose prompt" --json\n'
        ),
    )
    parser.add_argument("prompt", nargs="?", help="Prompt text to compress")
    parser.add_argument("--file", "-f", type=Path, help="Read prompt from file")
    parser.add_argument("--diff", action="store_true", help="Show unified diff of changes")
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Machine-readable JSON output",
    )
    parser.add_argument(
        "--patterns",
        type=Path,
        default=None,
        metavar="FILE",
        help=f"Filler patterns file (default: {_DEFAULT_PATTERNS_FILE})",
    )

    args = parser.parse_args(argv)

    # --- Resolve input ---
    if args.file is not None:
        try:
            text = args.file.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"Error reading file: {exc}", file=sys.stderr)
            return 1
    elif args.prompt is not None:
        text = args.prompt
    elif not sys.stdin.isatty():
        text = sys.stdin.read()
    else:
        parser.print_help()
        return 1

    if not text.strip():
        print("Error: empty input", file=sys.stderr)
        return 1

    patterns = load_filler_patterns(args.patterns)
    result = compress(text, patterns)

    if args.json_output:
        print(format_json(result))
    elif args.diff:
        print(format_diff(result), end="")
    else:
        print(format_output(result))
        print()
        print("--- Compressed text ---")
        print(result.compressed)

    return 0


if __name__ == "__main__":
    sys.exit(main())
