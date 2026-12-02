from pathlib import Path

import pytest

from ai_architect.config.settings import Settings
from ai_architect.storage.database import Database


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.delenv("AI_AGENT_CONFIG", raising=False)
    monkeypatch.delenv("AI_AGENT_HOME", raising=False)
    return Settings(project=tmp_path, home=tmp_path / "data")


@pytest.fixture
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "test.sqlite3")
