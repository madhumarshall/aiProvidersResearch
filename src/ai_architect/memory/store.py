from __future__ import annotations

from typing import Protocol

from ai_architect.storage.database import Database
from ai_architect.tools.safety import refuse_secrets

CATEGORIES = {"projects", "interests", "preferences", "learning", "discussions"}


class MemoryStore(Protocol):
    def remember(self, category: str, key: str, value: str) -> None: ...
    def forget(self, category: str, key: str) -> None: ...
    def show(self) -> list[dict[str, str]]: ...


class SQLiteMemory:
    def __init__(self, db: Database) -> None:
        self.db = db

    def remember(self, category: str, key: str, value: str) -> None:
        if category not in CATEGORIES:
            raise ValueError(f"Category must be one of: {', '.join(sorted(CATEGORIES))}")
        if not key.strip() or not value.strip() or len(key) > 100 or len(value) > 8000:
            raise ValueError("Memory requires a key (<=100 chars) and value (<=8000 chars)")
        refuse_secrets(f"{key}={value}")
        self.db.execute(
            "INSERT INTO memories(category,key,value) VALUES (?,?,?) "
            "ON CONFLICT(category,key) DO UPDATE SET value=excluded.value,"
            "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')",
            (category, key, value),
        )

    def forget(self, category: str, key: str) -> None:
        self.db.execute("DELETE FROM memories WHERE category=? AND key=?", (category, key))

    def show(self) -> list[dict[str, str]]:
        return self.db.rows(
            "SELECT category,key,value,updated_at FROM memories ORDER BY category,key"
        )

    def context(self, limit: int = 4000) -> str:
        return "\n".join(f"{r['category']}/{r['key']}: {r['value']}" for r in self.show())[:limit]
