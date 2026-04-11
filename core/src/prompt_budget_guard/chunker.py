"""Semantic code chunking using Tree-sitter with a line-based fallback."""

from __future__ import annotations

import bisect
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import tiktoken
import tree_sitter_go as tree_sitter_go
import tree_sitter_javascript as tree_sitter_javascript
import tree_sitter_python as tree_sitter_python
import tree_sitter_rust as tree_sitter_rust
import tree_sitter_typescript as tree_sitter_typescript
from tree_sitter import Language, Node, Parser


class ChunkType(StrEnum):
    IMPORTS = "imports"
    DECLARATION = "declaration"
    LINE = "line"


@dataclass(frozen=True, slots=True)
class Chunk:
    """A slice of source code with token accounting and metadata."""

    content: str
    start_line: int
    end_line: int
    token_count: int
    chunk_type: ChunkType
    language: str


_ENCODING = tiktoken.get_encoding("cl100k_base")


def _count_tokens(text: str) -> int:
    return len(_ENCODING.encode(text))


def _line_start_bytes(data: bytes) -> list[int]:
    starts = [0]
    i = 0
    while True:
        j = data.find(b"\n", i)
        if j == -1:
            break
        starts.append(j + 1)
        i = j + 1
    return starts


def _byte_to_line_1_indexed(line_starts: list[int], byte_idx: int) -> int:
    if not line_starts:
        return 1
    pos = max(0, min(byte_idx, line_starts[-1]))
    return bisect.bisect_right(line_starts, pos)


def _span_lines_1_indexed(
    line_starts: list[int], start_byte: int, end_byte: int, source_len: int
) -> tuple[int, int]:
    end_byte = max(start_byte, min(end_byte, source_len))
    start_line = _byte_to_line_1_indexed(line_starts, start_byte)
    if end_byte > start_byte:
        last_char = end_byte - 1
        end_line = _byte_to_line_1_indexed(line_starts, last_char)
    else:
        end_line = start_line
    return start_line, end_line


def _decode_span(source: bytes, start: int, end: int) -> str:
    return source[start:end].decode("utf-8")


def _is_python_import(node: Node) -> bool:
    return node.type in (
        "import_statement",
        "import_from_statement",
        "future_import_statement",
    )


def _is_js_import_export(node: Node) -> bool:
    if node.type == "import_statement":
        return True
    if node.type != "export_statement":
        return False
    for child in node.named_children:
        if child.type in (
            "import_clause",
            "namespace_import",
            "named_imports",
            "import_require_clause",
        ):
            return True
    for i, child in enumerate(node.children):
        if child.type == "from" and i > 0 and node.children[i - 1].type == "*":
            return True
    return False


def _is_go_import(node: Node) -> bool:
    return node.type == "import_declaration"


def _is_rust_import(node: Node) -> bool:
    return node.type in ("use_declaration", "extern_crate_declaration")


def _is_ts_import_export(node: Node) -> bool:
    if node.type == "import_statement":
        return True
    if node.type != "export_statement":
        return False
    for child in node.named_children:
        if child.type in ("import_clause", "namespace_import", "named_imports"):
            return True
    for i, child in enumerate(node.children):
        if child.type == "from" and i > 0 and node.children[i - 1].type == "*":
            return True
    return False


def _is_python_method_like(node: Node) -> bool:
    if node.type == "function_definition":
        return True
    if node.type == "decorated_definition":
        return any(c.type == "function_definition" for c in node.named_children)
    return False


def _python_class_spans(class_node: Node) -> list[tuple[int, int]]:
    body = class_node.child_by_field_name("body")
    if body is None:
        return [(class_node.start_byte, class_node.end_byte)]
    children = list(body.named_children)
    if not children:
        return [(class_node.start_byte, class_node.end_byte)]
    spans: list[tuple[int, int]] = []
    start = class_node.start_byte
    for child in children:
        if _is_python_method_like(child):
            if child.start_byte > start:
                spans.append((start, child.start_byte))
            spans.append((child.start_byte, child.end_byte))
            start = child.end_byte
    if class_node.end_byte > start:
        spans.append((start, class_node.end_byte))
    return [s for s in spans if s[0] < s[1]]


def _python_function_spans(func_node: Node) -> list[tuple[int, int]]:
    body = func_node.child_by_field_name("body")
    if body is None:
        return [(func_node.start_byte, func_node.end_byte)]
    boundaries: list[Node] = []
    for ch in body.named_children:
        if ch.type == "function_definition" or (
            ch.type == "decorated_definition"
            and any(c.type == "function_definition" for c in ch.named_children)
        ):
            boundaries.append(ch)
    if not boundaries:
        return [(func_node.start_byte, func_node.end_byte)]
    spans: list[tuple[int, int]] = []
    start = func_node.start_byte
    for b in boundaries:
        if b.start_byte > start:
            spans.append((start, b.start_byte))
        spans.append((b.start_byte, b.end_byte))
        start = b.end_byte
    if func_node.end_byte > start:
        spans.append((start, func_node.end_byte))
    return [s for s in spans if s[0] < s[1]]


def _python_declaration_spans(node: Node) -> list[tuple[int, int]]:
    if node.type == "class_definition":
        return _python_class_spans(node)
    if node.type == "function_definition":
        return _python_function_spans(node)
    if node.type == "decorated_definition":
        for c in node.named_children:
            if c.type == "class_definition":
                return _python_class_spans(c)
            if c.type == "function_definition":
                return _python_function_spans(c)
    return [(node.start_byte, node.end_byte)]


def _top_level_named_children(root: Node) -> list[Node]:
    return [c for c in root.named_children if c.type not in ("comment", "expression_statement")]


def _top_level_named_children_py(root: Node) -> list[Node]:
    return [c for c in root.named_children if c.type != "comment"]


def _leading_import_end_index(nodes: list[Node], is_import: Callable[[Node], bool]) -> int:
    i = 0
    while i < len(nodes) and is_import(nodes[i]):
        i += 1
    return i


def _line_chunks(
    source: bytes,
    line_starts: list[int],
    max_tokens: int,
    chunk_type: ChunkType,
    language: str,
) -> list[Chunk]:
    lines = source.decode("utf-8").splitlines(keepends=True)
    out: list[Chunk] = []
    cur: list[str] = []
    cur_start_line = 1
    line_no = 1

    def flush(end_line: int) -> None:
        nonlocal cur, cur_start_line
        if not cur:
            return
        text = "".join(cur)
        tokens = _count_tokens(text)
        out.append(
            Chunk(
                content=text,
                start_line=cur_start_line,
                end_line=end_line,
                token_count=tokens,
                chunk_type=chunk_type,
                language=language,
            )
        )
        cur = []

    for line in lines:
        line_len_tokens = _count_tokens(line)
        if line_len_tokens > max_tokens:
            flush(line_no - 1)
            for ch in line:
                out.append(
                    Chunk(
                        content=ch,
                        start_line=line_no,
                        end_line=line_no,
                        token_count=_count_tokens(ch),
                        chunk_type=chunk_type,
                        language=language,
                    )
                )
            cur_start_line = line_no + 1
            line_no += 1
            continue
        cand_text = "".join([*cur, line])
        if cur and _count_tokens(cand_text) > max_tokens:
            flush(line_no - 1)
            cur_start_line = line_no
            cur = [line]
        else:
            if not cur:
                cur_start_line = line_no
            cur.append(line)
        line_no += 1
    flush(line_no - 1)
    return out


def _shift_line_chunks(chunks: list[Chunk], first_line: int, language: str) -> list[Chunk]:
    out: list[Chunk] = []
    for c in chunks:
        delta = first_line - 1
        out.append(
            Chunk(
                content=c.content,
                start_line=c.start_line + delta,
                end_line=c.end_line + delta,
                token_count=c.token_count,
                chunk_type=c.chunk_type,
                language=language,
            )
        )
    return out


def _build_parser(language: Language) -> Parser:
    p = Parser()
    p.language = language
    return p


@dataclass(frozen=True, slots=True)
class _LangConfig:
    language: Language
    language_label: str
    is_import: Callable[[Node], bool]
    use_py_children: bool


def _config_for_path(path: Path) -> _LangConfig | None:
    ext = path.suffix.lower()
    if ext == ".py":
        return _LangConfig(
            language=Language(tree_sitter_python.language()),
            language_label="python",
            is_import=_is_python_import,
            use_py_children=True,
        )
    if ext in (".js", ".mjs", ".cjs"):
        return _LangConfig(
            language=Language(tree_sitter_javascript.language()),
            language_label="javascript",
            is_import=_is_js_import_export,
            use_py_children=False,
        )
    if ext == ".ts":
        return _LangConfig(
            language=Language(tree_sitter_typescript.language_typescript()),
            language_label="typescript",
            is_import=_is_ts_import_export,
            use_py_children=False,
        )
    if ext == ".tsx":
        return _LangConfig(
            language=Language(tree_sitter_typescript.language_tsx()),
            language_label="tsx",
            is_import=_is_ts_import_export,
            use_py_children=False,
        )
    if ext == ".go":
        return _LangConfig(
            language=Language(tree_sitter_go.language()),
            language_label="go",
            is_import=_is_go_import,
            use_py_children=False,
        )
    if ext == ".rs":
        return _LangConfig(
            language=Language(tree_sitter_rust.language()),
            language_label="rust",
            is_import=_is_rust_import,
            use_py_children=False,
        )
    return None


def _semantic_spans(
    cfg: _LangConfig, root: Node, source: bytes
) -> list[tuple[int, int, ChunkType]]:
    if cfg.use_py_children:
        children = _top_level_named_children_py(root)
    else:
        children = _top_level_named_children(root)
    if not children:
        return [(0, len(source), ChunkType.DECLARATION)]

    import_idx = _leading_import_end_index(children, cfg.is_import)
    spans: list[tuple[int, int, ChunkType]] = []

    if import_idx > 0:
        imp_start = children[0].start_byte
        imp_end = children[import_idx - 1].end_byte
        spans.append((imp_start, imp_end, ChunkType.IMPORTS))

    for node in children[import_idx:]:
        if cfg.language_label == "python":
            for s, e in _python_declaration_spans(node):
                spans.append((s, e, ChunkType.DECLARATION))
        else:
            spans.append((node.start_byte, node.end_byte, ChunkType.DECLARATION))

    if not spans:
        return [(0, len(source), ChunkType.DECLARATION)]

    if spans[0][0] > 0:
        spans.insert(0, (0, spans[0][0], ChunkType.DECLARATION))

    merged: list[tuple[int, int, ChunkType]] = []
    for s, e, t in spans:
        if s >= e:
            continue
        if merged and merged[-1][1] == s and merged[-1][2] == t:
            prev_s, _, prev_t = merged.pop()
            merged.append((prev_s, e, prev_t))
        else:
            merged.append((s, e, t))

    filled: list[tuple[int, int, ChunkType]] = []
    for s, e, t in merged:
        if filled and s > filled[-1][1]:
            filled.append((filled[-1][1], s, ChunkType.DECLARATION))
        filled.append((s, e, t))

    tail = filled[-1][1]
    if tail < len(source):
        filled.append((tail, len(source), ChunkType.DECLARATION))

    return filled


def _make_chunk(
    source: bytes,
    line_starts: list[int],
    start_b: int,
    end_b: int,
    ctype: ChunkType,
    language: str,
) -> Chunk:
    text = _decode_span(source, start_b, end_b)
    s_line, e_line = _span_lines_1_indexed(line_starts, start_b, end_b, len(source))
    return Chunk(
        content=text,
        start_line=s_line,
        end_line=e_line,
        token_count=_count_tokens(text),
        chunk_type=ctype,
        language=language,
    )


def _python_subspans_for_covering_node(node: Node | None) -> list[tuple[int, int]]:
    if node is None:
        return []
    if node.type in ("class_definition", "function_definition"):
        return _python_declaration_spans(node)
    if node.type == "decorated_definition":
        for c in node.named_children:
            if c.type in ("class_definition", "function_definition"):
                return _python_declaration_spans(c)
    return []


def _emit_span_chunks(
    source: bytes,
    line_starts: list[int],
    root: Node,
    cfg: _LangConfig,
    start_b: int,
    end_b: int,
    ctype: ChunkType,
    max_tokens: int,
) -> list[Chunk]:
    if start_b >= end_b:
        return []

    text = _decode_span(source, start_b, end_b)
    tokens = _count_tokens(text)
    if tokens <= max_tokens:
        return [_make_chunk(source, line_starts, start_b, end_b, ctype, cfg.language_label)]

    if ctype == ChunkType.IMPORTS:
        first_line = _span_lines_1_indexed(line_starts, start_b, start_b + 1, len(source))[0]
        return _shift_line_chunks(
            _line_chunks(
                source[start_b:end_b],
                _line_start_bytes(source[start_b:end_b]),
                max_tokens,
                ChunkType.IMPORTS,
                cfg.language_label,
            ),
            first_line,
            cfg.language_label,
        )

    if cfg.language_label != "python":
        first_line = _span_lines_1_indexed(line_starts, start_b, start_b + 1, len(source))[0]
        return _shift_line_chunks(
            _line_chunks(
                source[start_b:end_b],
                _line_start_bytes(source[start_b:end_b]),
                max_tokens,
                ChunkType.LINE,
                cfg.language_label,
            ),
            first_line,
            cfg.language_label,
        )

    node = _find_smallest_node_covering(root, start_b, end_b)
    sub = _python_subspans_for_covering_node(node)
    if len(sub) <= 1 or not sub:
        first_line = _span_lines_1_indexed(line_starts, start_b, start_b + 1, len(source))[0]
        return _shift_line_chunks(
            _line_chunks(
                source[start_b:end_b],
                _line_start_bytes(source[start_b:end_b]),
                max_tokens,
                ChunkType.LINE,
                cfg.language_label,
            ),
            first_line,
            cfg.language_label,
        )

    if all(_count_tokens(_decode_span(source, a, b)) <= max_tokens for a, b in sub):
        return [
            _make_chunk(source, line_starts, a, b, ChunkType.DECLARATION, cfg.language_label)
            for a, b in sub
        ]

    out: list[Chunk] = []
    for a, b in sub:
        out.extend(
            _emit_span_chunks(
                source, line_starts, root, cfg, a, b, ChunkType.DECLARATION, max_tokens
            )
        )
    return out


def chunk(file: Path, max_tokens: int) -> list[Chunk]:
    """Split *file* into token-bounded chunks, preferring semantic boundaries."""
    if max_tokens < 1:
        msg = "max_tokens must be at least 1"
        raise ValueError(msg)

    source = file.read_bytes()
    line_starts = _line_start_bytes(source)

    cfg = _config_for_path(file)
    if cfg is None:
        return _line_chunks(source, line_starts, max_tokens, ChunkType.LINE, "text")

    parser = _build_parser(cfg.language)
    tree = parser.parse(source)
    spans = _semantic_spans(cfg, tree.root_node, source)

    if not spans:
        return _line_chunks(source, line_starts, max_tokens, ChunkType.LINE, cfg.language_label)

    final: list[Chunk] = []
    for start_b, end_b, ctype in spans:
        final.extend(
            _emit_span_chunks(
                source,
                line_starts,
                tree.root_node,
                cfg,
                start_b,
                end_b,
                ctype,
                max_tokens,
            )
        )
    return final


def _find_smallest_node_covering(root: Node, start_b: int, end_b: int) -> Node | None:
    best: Node | None = None

    def visit(n: Node) -> None:
        nonlocal best
        if (
            n.start_byte <= start_b
            and n.end_byte >= end_b
            and (best is None or (n.end_byte - n.start_byte) < (best.end_byte - best.start_byte))
        ):
            best = n
        for c in n.children:
            visit(c)

    visit(root)
    return best
