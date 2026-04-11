"""Tests for prompt_budget_guard.chunker."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import tiktoken

from prompt_budget_guard.chunker import ChunkType, chunk

_ENC = tiktoken.get_encoding("cl100k_base")


def _tiktoken_len(text: str) -> int:
    return len(_ENC.encode(text))


def _assert_token_count_close(content: str, reported: int) -> None:
    actual = _tiktoken_len(content)
    if actual == 0:
        assert reported == 0
        return
    ratio = abs(reported - actual) / actual
    assert ratio <= 0.05, f"token_count {reported} vs tiktoken {actual} (ratio {ratio:.3f})"


def _assert_chunks_cover_source(source: str, chunks: list) -> None:
    assert "".join(c.content for c in chunks) == source


def _assert_imports_first(source: str, chunks: list) -> None:
    if not source.strip():
        return
    first_stmt = None
    for line in source.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            first_stmt = stripped
            break
    if first_stmt is None:
        return
    if first_stmt.startswith(("import ", "from ")):
        assert chunks[0].chunk_type == ChunkType.IMPORTS


@pytest.fixture
def max_tok() -> int:
    return 256


def test_chunk_python_class_boundaries(tmp_path: Path) -> None:
    max_tok = 40
    source = """import math

class Box:
    width: int = 0

    def area(self) -> int:
        return self.width * self.width

    def scale(self, factor: int) -> None:
        self.width *= factor
"""
    path = tmp_path / "box.py"
    path.write_text(source, encoding="utf-8")
    chunks = chunk(path, max_tok)
    _assert_chunks_cover_source(source, chunks)
    _assert_imports_first(source, chunks)
    for ch in chunks:
        _assert_token_count_close(ch.content, ch.token_count)
        assert ch.token_count <= max_tok
        assert ch.language == "python"

    decls = [c for c in chunks if c.chunk_type == ChunkType.DECLARATION and c.content.strip()]
    assert len(decls) >= 3
    assert "class Box:" in decls[0].content
    assert re.search(r"def area\(self\)", decls[1].content)
    assert re.search(r"def scale\(self", decls[2].content)


def test_chunk_python_function(tmp_path: Path, max_tok: int) -> None:
    source = """from typing import List


def summarize(values: List[int]) -> int:
    total = 0
    for v in values:
        total += v
    return total
"""
    path = tmp_path / "sum.py"
    path.write_text(source, encoding="utf-8")
    chunks = chunk(path, max_tok)
    _assert_chunks_cover_source(source, chunks)
    _assert_imports_first(source, chunks)
    for ch in chunks:
        _assert_token_count_close(ch.content, ch.token_count)
        assert ch.token_count <= max_tok

    body = next(
        c.content
        for c in chunks
        if c.chunk_type == ChunkType.DECLARATION and "def summarize" in c.content
    )
    assert "def summarize" in body
    assert "return total" in body


def test_chunk_python_decorated_definition(tmp_path: Path, max_tok: int) -> None:
    source = """import functools


def trace(fn):
    return fn


@trace
def wrapped(x: int) -> int:
    return x + 1
"""
    path = tmp_path / "decor.py"
    path.write_text(source, encoding="utf-8")
    chunks = chunk(path, max_tok)
    _assert_chunks_cover_source(source, chunks)
    for ch in chunks:
        _assert_token_count_close(ch.content, ch.token_count)
        assert ch.token_count <= max_tok

    wrapped_chunks = [c for c in chunks if "@trace" in c.content or "def wrapped" in c.content]
    assert wrapped_chunks
    merged = "\n".join(c.content for c in wrapped_chunks)
    assert "@trace" in merged
    assert "def wrapped" in merged


def test_chunk_python_async(tmp_path: Path, max_tok: int) -> None:
    source = """import asyncio


async def tick() -> None:
    await asyncio.sleep(0)
"""
    path = tmp_path / "asyncio_snippet.py"
    path.write_text(source, encoding="utf-8")
    chunks = chunk(path, max_tok)
    _assert_chunks_cover_source(source, chunks)
    for ch in chunks:
        _assert_token_count_close(ch.content, ch.token_count)
        assert ch.token_count <= max_tok

    fn = next(c for c in chunks if "async def tick" in c.content)
    assert "await asyncio.sleep" in fn.content


def test_chunk_python_nested_functions(tmp_path: Path, max_tok: int) -> None:
    source = """import sys


def outer():
    x = 1

    def inner():
        return x + 1

    return inner()
"""
    path = tmp_path / "nested.py"
    path.write_text(source, encoding="utf-8")
    chunks = chunk(path, max_tok)
    _assert_chunks_cover_source(source, chunks)
    for ch in chunks:
        _assert_token_count_close(ch.content, ch.token_count)
        assert ch.token_count <= max_tok

    outer_chunks = [c for c in chunks if "def outer" in c.content]
    assert outer_chunks
    outer_text = outer_chunks[0].content
    assert "def inner" in outer_text
    assert "return inner()" in outer_text


def test_chunk_unsupported_extension_line_fallback(tmp_path: Path, max_tok: int) -> None:
    source = "alpha\nbeta\ngamma\n"
    path = tmp_path / "note.txt"
    path.write_text(source, encoding="utf-8")
    chunks = chunk(path, max_tok)
    assert all(c.chunk_type == ChunkType.LINE for c in chunks)
    assert all(c.language == "text" for c in chunks)
    _assert_chunks_cover_source(source, chunks)
    for ch in chunks:
        _assert_token_count_close(ch.content, ch.token_count)
        assert ch.token_count <= max_tok
