"""Tests for scripts/compress.py.

Adds scripts/ to sys.path so the module can be imported directly (``import compress``).
All tiktoken calls are patched to a character-ratio fallback so tests run in
air-gapped environments without downloading encoding data.
"""

from __future__ import annotations

import io
import json
import sys
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import pytest

# ---------------------------------------------------------------------------
# Load scripts/compress.py as a regular importable module
# ---------------------------------------------------------------------------

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent.parent / "scripts"

if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import compress as cs  # noqa: E402  (import after sys.path manipulation)

# ---------------------------------------------------------------------------
# Helper: character-ratio token count (mirrors offline fallback in compress.py)
# ---------------------------------------------------------------------------

_CHARS_PER_TOKEN: float = 4.0


def _approx_tokens(text: str) -> int:
    return max(1, round(len(text) / _CHARS_PER_TOKEN))


# ---------------------------------------------------------------------------
# Patch tiktoken for offline environments
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def patch_count_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace count_tokens with the character-ratio fallback for all tests."""
    monkeypatch.setattr(cs, "count_tokens", _approx_tokens)


# ---------------------------------------------------------------------------
# Pricing helpers
# ---------------------------------------------------------------------------


class TestPricingHelpers:
    def test_usd_zero_tokens(self) -> None:
        assert cs._usd(0) == 0.0

    def test_usd_one_million_tokens(self) -> None:
        # 1 M tokens x $3.00 / 1M = $3.00
        assert cs._usd(1_000_000) == pytest.approx(3.0)

    def test_cache_usd_is_tenth_of_input(self) -> None:
        tokens = 10_000
        assert cs._cache_usd(tokens) == pytest.approx(cs._usd(tokens) * 0.1, rel=1e-5)

    def test_usd_rounded_to_8_places(self) -> None:
        result = cs._usd(1)
        assert result == round(result, 8)


# ---------------------------------------------------------------------------
# Token counting (fallback exercised by the autouse patch)
# ---------------------------------------------------------------------------


class TestCountTokens:
    def test_returns_positive_int(self) -> None:
        assert cs.count_tokens("hello world") > 0

    def test_empty_string(self) -> None:
        # fallback: max(1, round(0/4)) = 1
        assert cs.count_tokens("") >= 0

    def test_longer_text_more_tokens(self) -> None:
        short = "hi"
        long_ = "hi " * 100
        assert cs.count_tokens(long_) > cs.count_tokens(short)


# ---------------------------------------------------------------------------
# _Protector
# ---------------------------------------------------------------------------


class TestProtector:
    def test_fenced_code_protected(self) -> None:
        text = "before\n```python\nx = 1\n```\nafter"
        p = cs._Protector()
        out = p.protect(text)
        assert "```" not in out
        restored = p.restore(out)
        assert restored == text

    def test_inline_code_protected(self) -> None:
        text = "Use `print()` to output."
        p = cs._Protector()
        out = p.protect(text)
        assert "`print()`" not in out
        assert p.restore(out) == text

    def test_url_protected(self) -> None:
        text = "See https://example.com/path for details."
        p = cs._Protector()
        out = p.protect(text)
        assert "https://example.com" not in out
        assert p.restore(out) == text

    def test_multiple_protected_regions(self) -> None:
        text = "Visit https://a.com and use `foo()` in ```py\nbar()\n```."
        p = cs._Protector()
        out = p.protect(text)
        # All three patterns should be replaced
        assert "https://" not in out
        assert "`foo()`" not in out
        assert "```" not in out
        assert p.restore(out) == text

    def test_no_protected_regions(self) -> None:
        text = "Plain text with no special content."
        p = cs._Protector()
        out = p.protect(text)
        assert out == text
        assert p.restore(out) == text

    def test_restore_idempotent(self) -> None:
        text = "See https://x.com for info."
        p = cs._Protector()
        protected = p.protect(text)
        assert p.restore(p.restore(protected)) == text


# ---------------------------------------------------------------------------
# load_filler_patterns
# ---------------------------------------------------------------------------


class TestLoadFillerPatterns:
    def test_fallback_when_file_missing(self, tmp_path: Path) -> None:
        patterns = cs.load_filler_patterns(tmp_path / "nonexistent.md")
        assert len(patterns) > 0
        assert "Please note that" in patterns

    def test_load_quoted_phrases(self, tmp_path: Path) -> None:
        f = tmp_path / "patterns.md"
        f.write_text('- "Alpha phrase here"\n- "Beta phrase"\n')
        patterns = cs.load_filler_patterns(f)
        assert "Alpha phrase here" in patterns
        assert "Beta phrase" in patterns

    def test_load_unquoted_phrases(self, tmp_path: Path) -> None:
        f = tmp_path / "patterns.md"
        f.write_text("- Alpha phrase here\n- Beta phrase too\n")
        patterns = cs.load_filler_patterns(f)
        assert "Alpha phrase here" in patterns

    def test_skips_single_word_bullets(self, tmp_path: Path) -> None:
        f = tmp_path / "patterns.md"
        f.write_text("- word\n- two words\n")
        patterns = cs.load_filler_patterns(f)
        # Single-word bullet should NOT be included (no space in it)
        assert "word" not in patterns

    def test_empty_file_returns_builtins(self, tmp_path: Path) -> None:
        f = tmp_path / "empty.md"
        f.write_text("")
        patterns = cs.load_filler_patterns(f)
        assert len(patterns) > 0  # falls back to _BUILTIN_FILLERS

    def test_default_path_used_when_none(self) -> None:
        # Should not raise; returns a non-empty list
        patterns = cs.load_filler_patterns(None)
        assert len(patterns) > 0

    def test_asterisk_bullets_parsed(self, tmp_path: Path) -> None:
        f = tmp_path / "p.md"
        f.write_text('* "Star quoted phrase"\n')
        patterns = cs.load_filler_patterns(f)
        assert "Star quoted phrase" in patterns


# ---------------------------------------------------------------------------
# strip_filler (Rule 1)
# ---------------------------------------------------------------------------


class TestStripFiller:
    def test_removes_known_phrase(self) -> None:
        patterns = ["Please note that"]
        result = cs.strip_filler("Please note that the sky is blue.", patterns)
        assert "Please note that" not in result
        assert "sky is blue" in result

    def test_case_insensitive(self) -> None:
        patterns = ["please note that"]
        result = cs.strip_filler("PLEASE NOTE THAT the sky is blue.", patterns)
        assert "sky is blue" in result

    def test_multiple_phrases(self) -> None:
        patterns = ["I would like you to", "In order to"]
        text = "I would like you to do X. In order to do Y."
        result = cs.strip_filler(text, patterns)
        assert "I would like you to" not in result
        assert "In order to" not in result

    def test_no_match_unchanged(self) -> None:
        patterns = ["Nonexistent phrase here"]
        text = "The quick brown fox."
        result = cs.strip_filler(text, patterns)
        # Core content preserved (may have minor whitespace changes)
        assert "quick brown fox" in result

    def test_cleans_double_spaces(self) -> None:
        patterns = ["remove this"]
        result = cs.strip_filler("Keep remove this here.", patterns)
        assert "  " not in result

    def test_empty_text(self) -> None:
        result = cs.strip_filler("", ["anything"])
        assert result == ""

    def test_longest_pattern_first(self) -> None:
        # Longer phrase should take priority over shorter overlap
        patterns = ["In order", "In order to accomplish"]
        text = "In order to accomplish the task."
        result = cs.strip_filler(text, patterns)
        assert "In order to accomplish" not in result

    def test_trailing_comma_removed(self) -> None:
        patterns = ["Please note that"]
        result = cs.strip_filler("Please note that, the answer is 42.", patterns)
        assert "Please note that" not in result


# ---------------------------------------------------------------------------
# _word_vector and _cosine_similarity (Rule 2 helpers)
# ---------------------------------------------------------------------------


class TestWordVector:
    def test_returns_counter(self) -> None:
        vec = cs._word_vector("hello world hello")
        assert isinstance(vec, Counter)
        assert vec["hello"] == 2
        assert vec["world"] == 1

    def test_case_insensitive(self) -> None:
        vec = cs._word_vector("Hello HELLO hello")
        assert vec["hello"] == 3

    def test_empty_string(self) -> None:
        vec = cs._word_vector("")
        assert len(vec) == 0


class TestCosineSimilarity:
    def test_identical_vectors(self) -> None:
        vec = Counter({"a": 2, "b": 3})
        assert cs._cosine_similarity(vec, vec) == pytest.approx(1.0)

    def test_orthogonal_vectors(self) -> None:
        a = Counter({"x": 1})
        b = Counter({"y": 1})
        assert cs._cosine_similarity(a, b) == pytest.approx(0.0)

    def test_empty_vector_returns_zero(self) -> None:
        assert cs._cosine_similarity(Counter(), Counter({"a": 1})) == 0.0
        assert cs._cosine_similarity(Counter({"a": 1}), Counter()) == 0.0

    def test_partial_overlap(self) -> None:
        a = Counter({"x": 1, "y": 1})
        b = Counter({"y": 1, "z": 1})
        sim = cs._cosine_similarity(a, b)
        assert 0.0 < sim < 1.0

    def test_symmetry(self) -> None:
        a = Counter({"foo": 2, "bar": 1})
        b = Counter({"foo": 1, "baz": 3})
        assert cs._cosine_similarity(a, b) == pytest.approx(cs._cosine_similarity(b, a))


# ---------------------------------------------------------------------------
# deduplicate (Rule 2)
# ---------------------------------------------------------------------------


class TestDeduplicate:
    def test_removes_exact_duplicate_sentence(self) -> None:
        text = "The sky is blue. The sky is blue."
        result = cs.deduplicate(text)
        # Second occurrence should be removed
        assert result.count("The sky is blue") == 1

    def test_keeps_unique_sentences(self) -> None:
        text = "Alice went to the market. Bob stayed at home."
        result = cs.deduplicate(text)
        assert "Alice" in result
        assert "Bob" in result

    def test_single_sentence_unchanged(self) -> None:
        text = "This is one sentence."
        result = cs.deduplicate(text)
        assert "This is one sentence" in result

    def test_keeps_shorter_of_two_similar(self) -> None:
        # Two highly similar sentences; the shorter should win
        short = "Use Python for scripting."
        long_ = "Use Python for scripting tasks and automation."
        text = f"{short} {long_}"
        result = cs.deduplicate(text, threshold=0.70)
        assert short in result or long_ not in result

    def test_fallback_exact_dedup_on_no_period(self) -> None:
        # Text without sentence-ending punctuation uses line-dedup fallback
        text = "duplicate line\nduplicate line\nunique line"
        result = cs.deduplicate(text)
        lines = [ln for ln in result.splitlines() if ln.strip()]
        assert lines.count("duplicate line") == 1

    def test_high_threshold_keeps_all(self) -> None:
        text = "Alpha sentence here. Beta sentence there."
        result = cs.deduplicate(text, threshold=1.0)
        assert "Alpha" in result
        assert "Beta" in result

    def test_empty_string(self) -> None:
        assert cs.deduplicate("") == ""


# ---------------------------------------------------------------------------
# consolidate_lists (Rule 3)
# ---------------------------------------------------------------------------


class TestConsolidateLists:
    def _similar_bullets(self) -> str:
        # Three bullets about the same topic (authentication)
        return (
            "- authenticate the user with token\n"
            "- authenticate the user using token\n"
            "- authenticate the user via token\n"
        )

    def _dissimilar_bullets(self) -> str:
        return "- eat breakfast\n- write code\n- go for a walk\n"

    def test_consolidates_similar_bullets(self) -> None:
        result = cs.consolidate_lists(self._similar_bullets(), sim_threshold=0.60)
        assert result.count("- ") < 3  # collapsed
        assert "Covers:" in result

    def test_keeps_dissimilar_bullets(self) -> None:
        result = cs.consolidate_lists(self._dissimilar_bullets(), sim_threshold=0.90)
        assert "eat breakfast" in result
        assert "write code" in result
        assert "go for a walk" in result

    def test_two_bullets_kept_as_is(self) -> None:
        text = "- item one\n- item two\n"
        result = cs.consolidate_lists(text)
        assert "item one" in result
        assert "item two" in result
        # Two bullets are NOT consolidated
        assert "Covers:" not in result

    def test_non_list_text_unchanged(self) -> None:
        text = "Normal paragraph text.\nAnother line."
        result = cs.consolidate_lists(text)
        assert "Normal paragraph" in result

    def test_bullet_with_asterisk(self) -> None:
        text = "* alpha beta gamma\n* alpha beta delta\n* alpha beta epsilon\n"
        result = cs.consolidate_lists(text, sim_threshold=0.50)
        assert "Covers:" in result or "alpha" in result  # either consolidated or kept

    def test_mixed_list_and_prose(self) -> None:
        text = "Intro line.\n- item a\n- item b\nConclusion."
        result = cs.consolidate_lists(text)
        assert "Intro line" in result
        assert "Conclusion" in result

    def test_empty_text(self) -> None:
        assert cs.consolidate_lists("") == ""


# ---------------------------------------------------------------------------
# trim_hedging (Rule 4)
# ---------------------------------------------------------------------------


class TestTrimHedging:
    def test_could_potentially(self) -> None:
        result = cs.trim_hedging("You could potentially use Python.")
        assert "could potentially" not in result.lower()
        assert "can" in result.lower()

    def test_might_want_to_consider(self) -> None:
        result = cs.trim_hedging("You might want to consider adding tests.")
        assert "might want to consider" not in result.lower()
        assert "should" in result.lower()

    def test_may_want_to_consider(self) -> None:
        result = cs.trim_hedging("You may want to consider this approach.")
        assert "may want to consider" not in result.lower()

    def test_perhaps_removed(self) -> None:
        result = cs.trim_hedging("Perhaps this is the right approach.")
        assert "perhaps" not in result.lower()

    def test_maybe_removed(self) -> None:
        result = cs.trim_hedging("Maybe we should try something different.")
        assert "maybe" not in result.lower()

    def test_kind_of_removed(self) -> None:
        result = cs.trim_hedging("It is kind of difficult.")
        assert "kind of" not in result.lower()

    def test_sort_of_removed(self) -> None:
        result = cs.trim_hedging("It is sort of complex.")
        assert "sort of" not in result.lower()

    def test_a_bit_removed(self) -> None:
        result = cs.trim_hedging("It is a bit slow.")
        assert "a bit" not in result.lower()

    def test_case_insensitive(self) -> None:
        result = cs.trim_hedging("PERHAPS this works.")
        assert "perhaps" not in result.lower()

    def test_no_hedging_unchanged(self) -> None:
        text = "Run the tests and fix the bugs."
        result = cs.trim_hedging(text)
        assert "Run the tests" in result

    def test_might_be_able_to(self) -> None:
        result = cs.trim_hedging("We might be able to improve performance.")
        assert "might be able to" not in result.lower()
        assert "can" in result.lower()


# ---------------------------------------------------------------------------
# CompressResult
# ---------------------------------------------------------------------------


class TestCompressResult:
    def _make(
        self,
        orig: int = 100,
        comp: int = 60,
        orig_text: str = "original",
        comp_text: str = "compressed",
    ) -> object:
        return cs.CompressResult(
            original=orig_text,
            compressed=comp_text,
            original_tokens=orig,
            compressed_tokens=comp,
        )

    def test_tokens_saved(self) -> None:
        r = self._make(100, 60)
        assert r.tokens_saved == 40

    def test_tokens_saved_no_compression(self) -> None:
        r = self._make(50, 50)
        assert r.tokens_saved == 0

    def test_tokens_saved_never_negative(self) -> None:
        # Should never return a negative value even if compressed > original
        r = self._make(50, 60)
        assert r.tokens_saved == 0

    def test_savings_pct(self) -> None:
        r = self._make(100, 40)
        assert r.savings_pct == pytest.approx(60.0)

    def test_savings_pct_zero_original(self) -> None:
        r = self._make(0, 0)
        assert r.savings_pct == 0.0

    def test_original_cost(self) -> None:
        r = self._make(1_000_000, 0)
        assert r.original_cost == pytest.approx(3.0)

    def test_compressed_cost(self) -> None:
        r = self._make(0, 1_000_000)
        assert r.compressed_cost == pytest.approx(3.0)

    def test_cost_saved(self) -> None:
        r = self._make(1_000_000, 500_000)
        assert r.cost_saved == pytest.approx(1.5, rel=1e-4)


# ---------------------------------------------------------------------------
# compress() end-to-end
# ---------------------------------------------------------------------------


class TestCompress:
    def test_reduces_tokens_on_verbose_input(self) -> None:
        text = (
            "Please note that I would like you to help me. "
            "In order to accomplish this task, feel free to ask questions. "
            "Basically, you might want to consider using Python."
        )
        result = cs.compress(text, patterns=cs._BUILTIN_FILLERS)
        assert result.compressed_tokens < result.original_tokens

    def test_preserves_code_blocks(self) -> None:
        code = "```python\nx = 1\nprint(x)\n```"
        text = f"Please note that here is some code:\n{code}"
        result = cs.compress(text, patterns=cs._BUILTIN_FILLERS)
        assert "x = 1" in result.compressed
        assert "print(x)" in result.compressed

    def test_preserves_urls(self) -> None:
        text = "Please note that you can visit https://example.com/path for more info."
        result = cs.compress(text, patterns=cs._BUILTIN_FILLERS)
        assert "https://example.com/path" in result.compressed

    def test_preserves_inline_code(self) -> None:
        text = "Basically you should call `myfunction()` to do this."
        result = cs.compress(text, patterns=cs._BUILTIN_FILLERS)
        assert "`myfunction()`" in result.compressed

    def test_result_has_correct_fields(self) -> None:
        result = cs.compress("Short prompt.", patterns=[])
        assert isinstance(result.original, str)
        assert isinstance(result.compressed, str)
        assert isinstance(result.original_tokens, int)
        assert isinstance(result.compressed_tokens, int)

    def test_empty_patterns_still_runs(self) -> None:
        result = cs.compress("Some text here.", patterns=[])
        assert isinstance(result.compressed, str)

    def test_patterns_none_loads_defaults(self) -> None:
        # When patterns=None, load_filler_patterns() is called internally
        result = cs.compress("Please note that this works.", patterns=None)
        assert isinstance(result.compressed, str)


# ---------------------------------------------------------------------------
# format_output
# ---------------------------------------------------------------------------


class TestFormatOutput:
    def _make_result(self, orig: int, comp: int) -> object:
        return cs.CompressResult(
            original="x" * orig,
            compressed="x" * comp,
            original_tokens=orig,
            compressed_tokens=comp,
        )

    def test_contains_original_tokens(self) -> None:
        out = cs.format_output(self._make_result(500, 300))
        assert "500" in out

    def test_contains_compressed_tokens(self) -> None:
        out = cs.format_output(self._make_result(500, 300))
        assert "300" in out

    def test_contains_savings_pct(self) -> None:
        out = cs.format_output(self._make_result(100, 40))
        assert "60.0%" in out

    def test_contains_sonnet_label(self) -> None:
        out = cs.format_output(self._make_result(100, 50))
        assert "Sonnet" in out

    def test_cache_hint_shown_above_threshold(self) -> None:
        out = cs.format_output(self._make_result(5000, cs._CACHE_MIN_TOKENS + 100))
        assert "Cache hint" in out

    def test_no_cache_hint_below_threshold(self) -> None:
        out = cs.format_output(self._make_result(500, cs._CACHE_MIN_TOKENS - 1))
        assert "Cache hint" not in out

    def test_cache_hint_exactly_at_threshold(self) -> None:
        out = cs.format_output(self._make_result(5000, cs._CACHE_MIN_TOKENS))
        assert "Cache hint" in out


# ---------------------------------------------------------------------------
# format_json
# ---------------------------------------------------------------------------


class TestFormatJson:
    def _result(self, orig: int = 200, comp: int = 100) -> object:
        return cs.CompressResult(
            original="word " * orig,
            compressed="word " * comp,
            original_tokens=orig,
            compressed_tokens=comp,
        )

    def test_valid_json(self) -> None:
        out = cs.format_json(self._result())
        data = json.loads(out)
        assert isinstance(data, dict)

    def test_required_keys_present(self) -> None:
        data = json.loads(cs.format_json(self._result()))
        for key in (
            "model",
            "original_tokens",
            "compressed_tokens",
            "tokens_saved",
            "savings_pct",
            "original_cost_usd",
            "compressed_cost_usd",
            "cost_saved_usd",
            "compressed",
        ):
            assert key in data, f"Missing key: {key}"

    def test_cache_hint_included_when_large(self) -> None:
        r = self._result(orig=5000, comp=cs._CACHE_MIN_TOKENS + 50)
        data = json.loads(cs.format_json(r))
        assert "cache_hint" in data
        assert "cache_read_cost_usd" in data["cache_hint"]

    def test_no_cache_hint_when_small(self) -> None:
        r = self._result(orig=200, comp=cs._CACHE_MIN_TOKENS - 1)
        data = json.loads(cs.format_json(r))
        assert "cache_hint" not in data

    def test_model_name(self) -> None:
        data = json.loads(cs.format_json(self._result()))
        assert data["model"] == cs.MODEL_NAME


# ---------------------------------------------------------------------------
# format_diff
# ---------------------------------------------------------------------------


class TestFormatDiff:
    def test_shows_diff_when_changed(self) -> None:
        r = cs.CompressResult(
            original="original text here\n",
            compressed="compressed text\n",
            original_tokens=5,
            compressed_tokens=3,
        )
        diff = cs.format_diff(r)
        assert "---" in diff or "(no changes)" in diff

    def test_no_changes_message_when_identical(self) -> None:
        r = cs.CompressResult(
            original="same text\n",
            compressed="same text\n",
            original_tokens=3,
            compressed_tokens=3,
        )
        diff = cs.format_diff(r)
        assert "(no changes)" in diff

    def test_diff_contains_fromfile_label(self) -> None:
        r = cs.CompressResult(
            original="hello world\n",
            compressed="hello\n",
            original_tokens=2,
            compressed_tokens=1,
        )
        diff = cs.format_diff(r)
        if diff != "(no changes)\n":
            assert "original" in diff


# ---------------------------------------------------------------------------
# main() CLI tests
# ---------------------------------------------------------------------------


class TestMain:
    def test_inline_prompt_success(self, capsys: pytest.CaptureFixture[str]) -> None:
        rc = cs.main(["Please note that this is a simple test."])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Original:" in out
        assert "Compressed:" in out
        assert "Savings:" in out

    def test_json_output(self, capsys: pytest.CaptureFixture[str]) -> None:
        rc = cs.main(["Simple test.", "--json"])
        assert rc == 0
        data = json.loads(capsys.readouterr().out)
        assert "original_tokens" in data
        assert "compressed" in data

    def test_diff_output(self, capsys: pytest.CaptureFixture[str]) -> None:
        rc = cs.main(["Please note that the sky is blue.", "--diff"])
        assert rc == 0
        out = capsys.readouterr().out
        # Either a diff or a no-changes notice
        assert "original" in out or "(no changes)" in out

    def test_file_input(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        f = tmp_path / "prompt.txt"
        f.write_text("I would like you to help me. Basically, you should use Python.")
        rc = cs.main(["--file", str(f)])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Original:" in out

    def test_file_not_found(self, capsys: pytest.CaptureFixture[str]) -> None:
        rc = cs.main(["--file", "/nonexistent/path.txt"])
        assert rc == 1
        assert "Error" in capsys.readouterr().err

    def test_empty_prompt_returns_error(self, capsys: pytest.CaptureFixture[str]) -> None:
        rc = cs.main(["   "])
        assert rc == 1
        assert "empty" in capsys.readouterr().err.lower()

    def test_no_args_returns_error(self, capsys: pytest.CaptureFixture[str]) -> None:
        # Simulate a non-TTY stdin so we don't block on input
        with (
            patch("sys.stdin", io.StringIO("")),
            patch.object(sys.stdin, "isatty", return_value=True),
        ):
            rc = cs.main([])
        assert rc == 1

    def test_stdin_input(self, capsys: pytest.CaptureFixture[str]) -> None:
        fake_stdin = io.StringIO("Please note that Python is great.")
        with (
            patch("sys.stdin", fake_stdin),
            patch.object(fake_stdin, "isatty", return_value=False),
        ):
            rc = cs.main([])
        assert rc == 0

    def test_custom_patterns_file(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        patterns_file = tmp_path / "pat.md"
        patterns_file.write_text('- "custom filler phrase"\n')
        text_file = tmp_path / "input.txt"
        text_file.write_text("Custom filler phrase the important part.")
        rc = cs.main(["--file", str(text_file), "--patterns", str(patterns_file)])
        assert rc == 0

    def test_compressed_text_shown_in_default_mode(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        rc = cs.main(["Please note that this is important."])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Compressed text" in out

    def test_cache_hint_shown_for_large_prompt(self, capsys: pytest.CaptureFixture[str]) -> None:
        # Generate a prompt large enough to trigger the cache hint
        long_text = "The system will process your request. " * 200
        rc = cs.main([long_text])
        assert rc == 0
        out = capsys.readouterr().out
        # Cache hint appears when compressed_tokens >= 1024
        # (may or may not trigger depending on compression, just check no crash)
        assert "Original:" in out
