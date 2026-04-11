# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the ``pbg`` CLI (one-file, release-optimized)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

block_cipher = None

# PyInstaller sets SPECPATH to the directory containing this spec file.
SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parent
CORE_PRICING = REPO_ROOT / "core" / "pricing.toml"
ENTRY = SPEC_DIR / "src" / "pbg_cli" / "cli.py"
DASHBOARD_HTML = SPEC_DIR / "src" / "pbg_cli" / "dashboard.html"

datas: list[tuple[str, str]] = []
if CORE_PRICING.is_file():
    datas.append((str(CORE_PRICING), "prompt_budget_guard"))
if DASHBOARD_HTML.is_file():
    datas.append((str(DASHBOARD_HTML), "pbg_cli"))

hiddenimports = [
    "anthropic",
    "tiktoken",
    "tiktoken_ext",
    "tiktoken_ext.openai_public",
    "tree_sitter",
    "tree_sitter_python",
    "tree_sitter_javascript",
    "tree_sitter_typescript",
    "tree_sitter_go",
    "tree_sitter_rust",
    "importlib.resources",
    "sqlite3",
    "pydantic",
    "pydantic_core",
    "fastmcp",
    "rich",
    "rich.console",
    "rich.table",
    "rich.panel",
    "rich.text",
    "rich.box",
    "click",
    "prompt_budget_guard",
    "prompt_budget_guard.estimator",
    "prompt_budget_guard.compressor",
    "prompt_budget_guard.packer",
    "prompt_budget_guard.tracker",
    "prompt_budget_guard.chunker",
    "prompt_budget_guard.core",
    "prompt_budget_guard.core.migration",
    "pbg_cli",
    "pbg_cli.dashboard_data",
]

a = Analysis(
    [str(ENTRY)],
    pathex=[str(REPO_ROOT), str(SPEC_DIR / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="pbg",
    debug=False,
    bootloader_ignore_signals=False,
    strip=(
        sys.platform != "win32"
        and not bool(os.environ.get("PBG_PYINSTALLER_NO_STRIP"))
    ),
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
