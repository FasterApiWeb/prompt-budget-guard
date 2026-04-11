"""Tests for schema migration helpers."""

from __future__ import annotations

import sqlite3

import pytest

from prompt_budget_guard.core.migration import (
    TARGET_VERSION,
    get_version,
    migrate,
    migrate_path,
    set_version,
)


def test_migrate_applies_schema() -> None:
    conn = sqlite3.connect(":memory:")
    migrate(conn)
    assert get_version(conn) == TARGET_VERSION
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='usage_log'",
    ).fetchone()
    assert row is not None


def test_migrate_idempotent() -> None:
    conn = sqlite3.connect(":memory:")
    migrate(conn)
    v1 = get_version(conn)
    migrate(conn)
    assert get_version(conn) == v1


def test_migrate_downgrade_not_supported() -> None:
    conn = sqlite3.connect(":memory:")
    migrate(conn)
    with pytest.raises(RuntimeError, match="Downgrade"):
        migrate(conn, target=TARGET_VERSION - 1)


def test_set_and_get_version() -> None:
    conn = sqlite3.connect(":memory:")
    set_version(conn, 0)
    assert get_version(conn) == 0


def test_migrate_path_creates_file(tmp_path) -> None:
    db = tmp_path / "u.db"
    migrate_path(db)
    assert db.is_file()
    conn = sqlite3.connect(str(db))
    try:
        assert get_version(conn) == TARGET_VERSION
    finally:
        conn.close()
