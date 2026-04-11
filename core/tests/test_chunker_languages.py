"""Chunker coverage for non-Python languages and helpers."""

from __future__ import annotations

from pathlib import Path

import pytest

from prompt_budget_guard.chunker import chunk


def _join_chunks(path: Path, max_tok: int) -> str:
    return "".join(c.content for c in chunk(path, max_tok))


@pytest.mark.parametrize(
    ("ext", "source"),
    [
        (
            ".js",
            'import fs from "fs";\nexport function hello() {\n  return 1;\n}\n',
        ),
        (
            ".ts",
            'import type { X } from "./x";\nexport const n = 1;\n',
        ),
        (
            ".go",
            'package main\nimport "fmt"\nfunc main() {\nfmt.Println("hi")\n}\n',
        ),
        (
            ".rs",
            "use std::io;\npub fn demo() -> i32 {\n42\n}\n",
        ),
    ],
)
def test_chunk_supported_language_roundtrip(tmp_path: Path, ext: str, source: str) -> None:
    path = tmp_path / f"sample{ext}"
    path.write_text(source, encoding="utf-8")
    out = _join_chunks(path, 500)
    assert out == source


def test_chunk_max_tokens_minimum(tmp_path: Path) -> None:
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="max_tokens"):
        chunk(path, 0)


def test_chunk_empty_semantic_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.py"
    path.write_text("", encoding="utf-8")
    chunks = chunk(path, 100)
    assert chunks == [] or "".join(c.content for c in chunks) == ""
