-- prompt-budget-guard core schema  (version 1)
-- ============================================================
-- Allowed surface values: cli | vscode | mcp
-- ============================================================

-- ------------------------------------------------------------
-- usage_log  – one row per LLM API call
-- id is a client-generated UUID4 (TEXT) so callers get the
-- identifier back immediately without a second SELECT.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS usage_log (
    id          TEXT    PRIMARY KEY,          -- UUID4
    ts          TEXT    NOT NULL,             -- ISO-8601 UTC timestamp
    model       TEXT    NOT NULL,
    project     TEXT    NOT NULL DEFAULT 'default',
    tokens_in   INTEGER NOT NULL DEFAULT 0,
    tokens_out  INTEGER NOT NULL DEFAULT 0,
    cost_usd    REAL    NOT NULL DEFAULT 0.0,
    prompt_hash TEXT,                         -- SHA-256 hex, nullable
    surface     TEXT    NOT NULL DEFAULT 'cli'
                        CHECK (surface IN ('cli', 'vscode', 'mcp')),
    -- extra columns used by UsageTracker but not required by the spec
    session_id  TEXT,
    tags        TEXT    NOT NULL DEFAULT '[]',   -- JSON array
    metadata    TEXT    NOT NULL DEFAULT '{}'    -- JSON object
);

CREATE INDEX IF NOT EXISTS idx_usage_log_ts       ON usage_log (ts);
CREATE INDEX IF NOT EXISTS idx_usage_log_model    ON usage_log (model);
CREATE INDEX IF NOT EXISTS idx_usage_log_project  ON usage_log (project);
CREATE INDEX IF NOT EXISTS idx_usage_log_surface  ON usage_log (surface);
CREATE INDEX IF NOT EXISTS idx_usage_log_hash     ON usage_log (prompt_hash);
CREATE INDEX IF NOT EXISTS idx_usage_log_session  ON usage_log (session_id);

-- ------------------------------------------------------------
-- budgets  – per-project, per-period spending limits
-- period: daily | weekly | monthly  (open-ended; CHECK not
-- enforced so callers can add custom intervals without a schema
-- migration).
-- The UNIQUE constraint prevents duplicate (project, period) pairs.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS budgets (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    period       TEXT    NOT NULL DEFAULT 'monthly',
    project      TEXT    NOT NULL DEFAULT 'default',
    limit_tokens INTEGER NOT NULL DEFAULT 0,   -- 0 = no token cap
    limit_usd    REAL    NOT NULL DEFAULT 0.0, -- 0 = no USD cap
    created_at   TEXT    NOT NULL,             -- ISO-8601 UTC
    UNIQUE (project, period)
);

-- ------------------------------------------------------------
-- prompt_cache  – compressed prompt store for deduplication /
-- similarity search.  The FTS5 virtual table below mirrors
-- this table for full-text search.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS prompt_cache (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_hash       TEXT    NOT NULL UNIQUE, -- SHA-256 hex
    compressed_text   TEXT    NOT NULL,
    original_tokens   INTEGER NOT NULL DEFAULT 0,
    compressed_tokens INTEGER NOT NULL DEFAULT 0,
    last_used         TEXT    NOT NULL         -- ISO-8601 UTC
);

CREATE INDEX IF NOT EXISTS idx_prompt_cache_hash      ON prompt_cache (prompt_hash);
CREATE INDEX IF NOT EXISTS idx_prompt_cache_last_used ON prompt_cache (last_used);

-- FTS5 virtual table for similarity / keyword search on cached prompts.
-- Uses content= so the text is stored only in prompt_cache; the FTS5
-- index holds only the search structures.  The three triggers below keep
-- the index consistent with the content table.
CREATE VIRTUAL TABLE IF NOT EXISTS prompt_cache_fts USING fts5(
    prompt_hash UNINDEXED,
    compressed_text,
    content     = 'prompt_cache',
    content_rowid = 'id'
);

-- Triggers to keep FTS5 in sync with prompt_cache ----------------
CREATE TRIGGER IF NOT EXISTS trg_prompt_cache_ai
AFTER INSERT ON prompt_cache BEGIN
    INSERT INTO prompt_cache_fts (rowid, prompt_hash, compressed_text)
    VALUES (new.id, new.prompt_hash, new.compressed_text);
END;

CREATE TRIGGER IF NOT EXISTS trg_prompt_cache_ad
AFTER DELETE ON prompt_cache BEGIN
    INSERT INTO prompt_cache_fts (prompt_cache_fts, rowid, prompt_hash, compressed_text)
    VALUES ('delete', old.id, old.prompt_hash, old.compressed_text);
END;

CREATE TRIGGER IF NOT EXISTS trg_prompt_cache_au
AFTER UPDATE ON prompt_cache BEGIN
    INSERT INTO prompt_cache_fts (prompt_cache_fts, rowid, prompt_hash, compressed_text)
    VALUES ('delete', old.id, old.prompt_hash, old.compressed_text);
    INSERT INTO prompt_cache_fts (rowid, prompt_hash, compressed_text)
    VALUES (new.id, new.prompt_hash, new.compressed_text);
END;

-- ------------------------------------------------------------
-- alerts  – threshold-based notifications linked to a budget
-- threshold_pct: fire when (used / limit) * 100 >= threshold_pct
-- notified_at:   NULL = not yet fired
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS alerts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    budget_id     INTEGER NOT NULL REFERENCES budgets (id) ON DELETE CASCADE,
    threshold_pct REAL    NOT NULL,   -- e.g. 80.0 → fire at 80 % consumed
    notified_at   TEXT                -- ISO-8601 UTC, NULL until fired
);

CREATE INDEX IF NOT EXISTS idx_alerts_budget ON alerts (budget_id);
