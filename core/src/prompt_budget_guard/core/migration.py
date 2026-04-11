"""Version-based SQLite migration runner for prompt-budget-guard.

The current schema version is stored in SQLite's built-in ``PRAGMA
user_version``.  Each entry in :data:`MIGRATIONS` is a
``(target_version, sql)`` tuple; migrations are applied in ascending order
until the database reaches :data:`TARGET_VERSION`.

Typical usage
-------------
File-based database (called automatically by :class:`~prompt_budget_guard.tracker.UsageTracker`)::

    from prompt_budget_guard.core.migration import migrate_path
    migrate_path("usage.db")

In-memory / existing connection::

    import sqlite3
    from prompt_budget_guard.core.migration import migrate

    conn = sqlite3.connect(":memory:")
    migrate(conn)
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Migration catalogue
# ---------------------------------------------------------------------------

_SCHEMA_SQL = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")

#: List of ``(target_version, sql)`` tuples applied in ascending version order.
MIGRATIONS: list[tuple[int, str]] = [
    (1, _SCHEMA_SQL),
]

#: Highest schema version defined in :data:`MIGRATIONS`.
TARGET_VERSION: int = max(v for v, _ in MIGRATIONS)


# ---------------------------------------------------------------------------
# Version helpers
# ---------------------------------------------------------------------------


def get_version(conn: sqlite3.Connection) -> int:
    """Return the ``PRAGMA user_version`` value of *conn*."""
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0]) if row is not None else 0


def set_version(conn: sqlite3.Connection, version: int) -> None:
    """Write *version* into ``PRAGMA user_version`` of *conn*.

    The value is an integer literal interpolated directly into the PRAGMA
    statement—parameterised queries are not supported for PRAGMA.
    """
    conn.execute(f"PRAGMA user_version = {version:d}")


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


def migrate(conn: sqlite3.Connection, target: int = TARGET_VERSION) -> None:
    """Apply all pending migrations up to *target* schema version.

    Migrations are idempotent (``CREATE TABLE IF NOT EXISTS`` / ``CREATE INDEX
    IF NOT EXISTS``), so re-running them against an already-migrated database
    is safe.

    Each migration's SQL block is executed with
    :py:meth:`~sqlite3.Connection.executescript`, which always begins with an
    implicit ``COMMIT`` and runs every statement in the script before returning.
    The ``PRAGMA user_version`` is updated **after** the script succeeds, so a
    failed migration leaves the version at the last successfully applied value,
    making retries safe.

    Args:
        conn: An open :class:`sqlite3.Connection`.  Foreign-key enforcement is
              **not** toggled here—configure it before calling if desired.
        target: Desired schema version.  Defaults to the highest defined version.

    Raises:
        RuntimeError: If the database is already at a version *higher* than
                      *target* (downgrade is not supported).
        Exception: Re-raises any exception thrown by a migration script.
    """
    current = get_version(conn)

    if current > target:
        raise RuntimeError(
            f"Database is at schema version {current} but target is {target}. "
            "Downgrade is not supported."
        )

    if current == target:
        logger.debug("Schema already at v%d — nothing to migrate.", target)
        return

    for version, sql in sorted(MIGRATIONS, key=lambda t: t[0]):
        if version <= current or version > target:
            continue

        logger.info("Applying migration v%d → v%d …", current, version)
        try:
            conn.executescript(sql)  # implicit COMMIT + runs all DDL
            set_version(conn, version)
            logger.info("Migration to v%d complete.", version)
            current = version
        except Exception:
            logger.exception(
                "Migration to v%d failed; database remains at v%d.",
                version,
                current,
            )
            raise


def migrate_path(db_path: str | Path, target: int = TARGET_VERSION) -> None:
    """Open *db_path*, run pending migrations, then close the connection.

    Enables WAL journal mode and foreign-key enforcement before migrating.

    Args:
        db_path: File-system path to the SQLite database.  The file is created
                 if it does not exist.
        target: Desired schema version.  Defaults to :data:`TARGET_VERSION`.
    """
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        migrate(conn, target)
    finally:
        conn.close()
