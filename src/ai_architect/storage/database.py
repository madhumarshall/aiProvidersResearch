from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path
from typing import Any


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version > 2:
                raise RuntimeError(
                    "Database is newer than this application; upgrade the application"
                )
            if version == 0:
                schema = files("ai_architect.storage").joinpath("schema.sql").read_text()
                conn.executescript(f"BEGIN IMMEDIATE;\n{schema}\nPRAGMA user_version=1;\nCOMMIT;")
            if version < 2:
                migration = files("ai_architect.storage").joinpath("migration_002.sql").read_text()
                conn.executescript(
                    f"BEGIN IMMEDIATE;\n{migration}\nPRAGMA user_version=2;\nCOMMIT;"
                )

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA secure_delete=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def rows(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(row) for row in conn.execute(sql, args).fetchall()]

    def execute(self, sql: str, args: tuple[Any, ...] = ()) -> None:
        with self.connect() as conn:
            conn.execute(sql, args)


class SQLiteCache:
    """Cache port: callers use namespace + versioned content-derived keys."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self, namespace: str, key: str) -> Any:
        rows = self.db.rows(
            "SELECT value FROM cache WHERE namespace=? AND key=? AND expires_at>?",
            (namespace, key, time.time()),
        )
        return json.loads(rows[0]["value"]) if rows else None

    def put(self, namespace: str, key: str, value: Any, ttl: int = 86400) -> None:
        with self.db.connect() as conn:
            conn.execute("DELETE FROM cache WHERE expires_at<=?", (time.time(),))
            conn.execute(
                "INSERT OR REPLACE INTO cache VALUES (?,?,?,?)",
                (namespace, key, json.dumps(value), time.time() + ttl),
            )

    def clear(self) -> None:
        self.db.execute("DELETE FROM cache")
