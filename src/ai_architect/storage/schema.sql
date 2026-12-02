CREATE TABLE IF NOT EXISTS memories (
    category TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY(category, key)
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, mode TEXT NOT NULL,
    model TEXT NOT NULL, messages TEXT NOT NULL, summary TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learning (
    topic TEXT PRIMARY KEY, completed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cache (
    namespace TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
    expires_at REAL NOT NULL, PRIMARY KEY(namespace,key)
);
CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    provider TEXT NOT NULL, model TEXT NOT NULL, latency_ms REAL NOT NULL,
    input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
    cached_tokens INTEGER NOT NULL DEFAULT 0, cost_usd REAL,
    estimated INTEGER NOT NULL, cache_hit INTEGER NOT NULL DEFAULT 0,
    success INTEGER NOT NULL, tool_calls INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS snapshots (
    source TEXT PRIMARY KEY, url TEXT NOT NULL, content_hash TEXT NOT NULL,
    content TEXT NOT NULL, checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, url TEXT NOT NULL,
    at TEXT NOT NULL, old_hash TEXT NOT NULL, new_hash TEXT NOT NULL,
    diff TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_changes_at ON changes(at);
CREATE INDEX IF NOT EXISTS idx_metrics_at ON metrics(at);
