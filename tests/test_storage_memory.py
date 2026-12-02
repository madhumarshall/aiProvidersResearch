import sqlite3
import time
from pathlib import Path

import pytest

from ai_architect.agents.learning import Learning
from ai_architect.config.settings import Profile
from ai_architect.memory.session import Message, Session
from ai_architect.memory.store import SQLiteMemory
from ai_architect.models.provider import Usage
from ai_architect.storage.database import Database, SQLiteCache
from ai_architect.tools.metrics import Metrics


def test_memory_upsert_sql_binding_and_delete(db: Database) -> None:
    store = SQLiteMemory(db)
    key = "quote'; DROP TABLE memories; --"
    store.remember("projects", key, "first")
    store.remember("projects", key, "updated")
    assert store.show()[0]["value"] == "updated"
    assert len(store.show()) == 1
    store.forget("projects", key)
    assert store.show() == []
    with pytest.raises(ValueError):
        store.remember("unsupported", "key", "value")
    with pytest.raises(ValueError, match="credential"):
        store.remember("preferences", "bad", "password=not-a-real-password")
    with pytest.raises(ValueError, match="credential"):
        store.remember("preferences", "api_key", "test-only-value")


def test_session_opt_in_roundtrip_and_budget(db: Database) -> None:
    session = Session()
    session.messages = [
        Message("user", "old"),
        Message("assistant", "x" * 100),
        Message("user", "new"),
        Message("assistant", "answer"),
    ]
    assert db.rows("SELECT id FROM sessions") == []
    assert [m.content for m in session.context(20)] == ["new", "answer"]
    assert session.context(6) == []
    session.summary = "User prefers examples"
    session.save(db, "test-model")
    loaded = Session.load(db, session.id)
    assert loaded.messages == session.messages
    assert loaded.summary == session.summary
    session.messages.append(Message("user", "next"))
    session.save(db, "test-model")
    assert len(db.rows("SELECT id FROM sessions")) == 1
    with pytest.raises(ValueError, match="not found"):
        Session.load(db, "missing")


def test_cache_ttl_namespace_and_clear(db: Database) -> None:
    cache = SQLiteCache(db)
    cache.put("embedding", "same", [0.1, 0.2])
    cache.put("response", "same", "answer")
    assert cache.get("embedding", "same") == [0.1, 0.2]
    assert cache.get("response", "same") == "answer"
    db.execute("UPDATE cache SET expires_at=?", (time.time() - 1,))
    assert cache.get("response", "same") is None
    cache.put("response", "new", "text")
    assert len(db.rows("SELECT * FROM cache")) == 1
    cache.clear()
    assert db.rows("SELECT * FROM cache") == []


def test_transaction_rolls_back_and_rejects_newer_schema(db: Database, tmp_path: Path) -> None:
    with pytest.raises(sqlite3.IntegrityError), db.connect() as conn:
        conn.execute("INSERT INTO learning VALUES ('llms','now')")
        conn.execute("INSERT INTO learning VALUES ('llms','now')")
    assert db.rows("SELECT * FROM learning") == []
    db.execute("PRAGMA user_version=99")
    with pytest.raises(RuntimeError, match="newer"):
        Database(db.path)


def test_learning_adapts_to_prerequisites(db: Database) -> None:
    learning = Learning(db)
    assert learning.next() == "llms"
    with pytest.raises(ValueError, match="prerequisite"):
        learning.complete("agentic-ai")
    learning.complete("llms")
    assert learning.next() == "rag"
    learning.complete("rag")
    assert learning.next() == "mcp"
    learning.complete("mcp")
    assert learning.next() == "agentic-ai"
    assert learning.roadmap()[0]["completed"] is True


def test_costs_leave_missing_prices_unknown_and_account_for_cached_input(db: Database) -> None:
    metrics = Metrics(db)
    profile = Profile(provider="openai")
    metrics.record(profile, Usage(100, 10, 0, False), 20, True)
    assert metrics.summary()[0]["unpriced_requests"] == 1
    profile.input_per_million = 2
    profile.output_per_million = 4
    profile.cached_input_per_million = 1
    metrics.record(profile, Usage(100, 10, 40, False), 20, True)
    assert db.rows("SELECT cost_usd FROM metrics ORDER BY id")[1]["cost_usd"] == pytest.approx(
        (60 * 2 + 40 + 10 * 4) / 1_000_000
    )
