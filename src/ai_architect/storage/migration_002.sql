CREATE TABLE IF NOT EXISTS workspace_files (
    path TEXT PRIMARY KEY, digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workspace_state (
    key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_nodes (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL
        CHECK(kind IN ('concept','framework','technology','pattern'))
);
CREATE TABLE IF NOT EXISTS knowledge_edges (
    subject TEXT NOT NULL REFERENCES knowledge_nodes(id),
    relation TEXT NOT NULL,
    object TEXT NOT NULL REFERENCES knowledge_nodes(id),
    source TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY(subject,relation,object,source)
);
CREATE INDEX IF NOT EXISTS idx_knowledge_object ON knowledge_edges(object);
