from __future__ import annotations

import hashlib
import sqlite3
from typing import Any
from urllib.parse import urlsplit

from ai_architect.storage.database import Database
from ai_architect.tools.safety import refuse_secrets

KINDS = {"concept", "framework", "technology", "pattern"}


class KnowledgeGraph:
    def __init__(self, db: Database) -> None:
        self.db = db

    @property
    def enabled(self) -> bool:
        rows = self.db.rows("SELECT value FROM workspace_state WHERE key='graph_enabled'")
        return bool(rows and rows[0]["value"] == "1")

    def enable(self, enabled: bool) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO workspace_state VALUES ('graph_enabled',?)",
            ("1" if enabled else "0",),
        )

    @staticmethod
    def label(value: str) -> str:
        if not value.strip() or len(value) > 200 or any(ord(c) < 32 for c in value):
            raise ValueError("Graph labels must be nonempty, single-line and <=200 characters")
        refuse_secrets(value)
        return value.strip()

    def _node(self, conn: sqlite3.Connection, name: str, kind: str | None) -> str:
        name = self.label(name)
        if kind is not None and kind not in KINDS:
            raise ValueError("Graph kind must be concept, framework, technology or pattern")
        identity = hashlib.sha256(name.casefold().encode()).hexdigest()
        conn.execute(
            "INSERT INTO knowledge_nodes VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "kind=CASE WHEN ? IS NULL THEN knowledge_nodes.kind ELSE excluded.kind END",
            (identity, name, kind or "concept", kind),
        )
        return identity

    def node(self, name: str, kind: str) -> None:
        self.require_enabled()
        with self.db.connect() as conn:
            self._node(conn, name, kind)

    def require_enabled(self) -> None:
        if not self.enabled:
            raise ValueError("Knowledge graph is disabled. Use /graph enable.")

    def link(self, subject: str, relation: str, target: str, source: str) -> None:
        self.require_enabled()
        relation = self.label(relation).casefold()
        parts = urlsplit(source)
        if source != "user" and (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
        ):
            raise ValueError("Graph source must be a credential-free HTTPS URL or 'user'")
        refuse_secrets(source)
        with self.db.connect() as conn:
            left = self._node(conn, subject, None)
            right = self._node(conn, target, None)
            conn.execute(
                "INSERT OR IGNORE INTO knowledge_edges(subject,relation,object,source) "
                "VALUES (?,?,?,?)",
                (left, relation, right, source),
            )

    def search(self, term: str = "", limit: int = 25) -> list[dict[str, Any]]:
        self.require_enabled()
        if not 1 <= limit <= 100:
            raise ValueError("Graph limit must be between 1 and 100")
        return self.db.rows(
            "SELECT a.name AS subject,a.kind AS subject_kind,e.relation,b.name AS object,"
            "b.kind AS object_kind,e.source FROM knowledge_edges e "
            "JOIN knowledge_nodes a ON a.id=e.subject JOIN knowledge_nodes b ON b.id=e.object "
            "WHERE instr(lower(a.name),lower(?))>0 OR instr(lower(b.name),lower(?))>0 "
            "ORDER BY a.name,e.relation,b.name LIMIT ?",
            (term, term, limit),
        )
