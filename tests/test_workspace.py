import shutil
import sqlite3
from importlib.resources import files
from pathlib import Path

import pytest

from ai_architect.agents.runtime import Runtime
from ai_architect.config.settings import Settings
from ai_architect.storage.database import Database, SQLiteCache
from ai_architect.workspace.files import Reports, Skills
from ai_architect.workspace.graph import KnowledgeGraph


def test_default_state_is_folder_local_and_survives_checkout_relocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AI_AGENT_HOME", raising=False)
    monkeypatch.delenv("AI_AGENT_CONFIG", raising=False)
    original = tmp_path / "original"
    original.mkdir()
    (original / "MEMORY.md").write_text("Continue existing research", encoding="utf-8")
    runtime = Runtime(Settings(original))
    runtime.memory.remember("preferences", "format", "simple-examples")
    runtime.workspace.reports.save("latest", "Existing finding")
    relocated = tmp_path / "moved workspace"
    shutil.copytree(original, relocated)
    monkeypatch.chdir(tmp_path)
    resumed = Runtime(Settings(relocated))
    assert resumed.settings.home == relocated / ".data"
    assert resumed.db.path.is_relative_to(relocated)
    assert resumed.memory.show()[0]["value"] == "simple-examples"
    assert "Existing finding" in resumed.messages("Continue")[0].content
    assert (relocated / "MEMORY.md").read_text() == "Continue existing research"


def test_v1_migration_preserves_existing_records_and_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "v1.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.executescript(files("ai_architect.storage").joinpath("schema.sql").read_text())
        conn.execute("PRAGMA user_version=1")
        conn.execute("INSERT INTO memories(category,key,value) VALUES ('projects','old','keep')")
        conn.execute("INSERT INTO learning VALUES ('llms','2026-01-01')")
        conn.execute("INSERT INTO cache VALUES ('embeddings','old','[0.1]',9999999999)")
        conn.execute("INSERT INTO sessions VALUES ('old','2026-01-01','tutor','model','[]','keep')")
        conn.execute(
            "INSERT INTO snapshots VALUES ('old','https://example.com/','hash','keep','now')"
        )
    for _ in range(2):
        db = Database(path)
        assert db.rows("PRAGMA user_version")[0]["user_version"] == 2
        assert db.rows("SELECT value FROM memories")[0]["value"] == "keep"
        assert db.rows("SELECT topic FROM learning")[0]["topic"] == "llms"
        assert SQLiteCache(db).get("embeddings", "old") == [0.1]
        assert db.rows("SELECT summary FROM sessions")[0]["summary"] == "keep"
        assert db.rows("SELECT content FROM snapshots")[0]["content"] == "keep"
        assert not KnowledgeGraph(db).enabled


def test_startup_reuses_files_memory_reports_and_index_without_network(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import chromadb

    from ai_architect.tools.web import WebFetcher

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Startup must not fetch, connect to MCP, or open/rebuild Chroma")

    monkeypatch.setattr(WebFetcher, "fetch", forbidden)
    monkeypatch.setattr(chromadb, "PersistentClient", forbidden)
    root = settings.project
    for name in ("AGENTS.md", "MEMORY.md", "KNOWLEDGE.md", "SOURCES.md"):
        (root / name).write_text(f"{name}: retained-user-note", encoding="utf-8")
    (root / "config").mkdir()
    (root / "config" / "mcp.toml").write_text(
        '[servers.filesystem]\ncommand = "DO_NOT_EXECUTE"\n', encoding="utf-8"
    )
    (root / "reports").mkdir()
    (root / "reports" / "previous.md").write_text("Previous useful finding", encoding="utf-8")
    index = settings.data / "chroma"
    index.mkdir()
    (index / "sentinel").write_bytes(b"existing-vector-index")
    before = {p: p.read_bytes() for p in root.glob("*.md")}
    runtime = Runtime(settings)
    runtime.memory.remember("preferences", "format", "simple-examples")
    second = Runtime(settings)
    assert second.workspace.changed_files == []
    assert second.workspace.status()["reports"] == 1
    assert second.workspace.status()["cached_document_index"]
    assert second.workspace.status()["mcp_servers"] == ["filesystem"]
    assert (index / "sentinel").read_bytes() == b"existing-vector-index"
    context = second.messages("Continue our work")[0].content
    assert "retained-user-note" in context
    assert "Previous useful finding" in context
    assert "simple-examples" in context
    assert all(p.read_bytes() == content for p, content in before.items())
    (root / "MEMORY.md").write_text("User revised this fact", encoding="utf-8")
    second.workspace.reload()
    assert second.workspace.changed_files == ["MEMORY.md"]


def test_missing_workspace_files_are_not_recreated(settings: Settings) -> None:
    workspace = Runtime(settings).workspace
    assert workspace.status()["missing_files"] == [
        "AGENTS.md",
        "MEMORY.md",
        "KNOWLEDGE.md",
        "SOURCES.md",
    ]
    assert not (settings.project / "AGENTS.md").exists()
    assert not (settings.project / "skills").exists()
    assert not (settings.project / "reports").exists()


def test_failed_reload_preserves_previous_loaded_state_and_never_repairs_files(
    settings: Settings,
) -> None:
    path = settings.project / "MEMORY.md"
    path.write_text("Original note", encoding="utf-8")
    workspace = Runtime(settings).workspace
    path.write_text("User edited note", encoding="utf-8")
    broken = settings.project / "skills" / "broken" / "SKILL.md"
    broken.parent.mkdir(parents=True)
    broken.write_text("User's incomplete skill", encoding="utf-8")
    with pytest.raises(ValueError, match="required sections"):
        workspace.reload()
    assert workspace.documents["MEMORY.md"] == "Original note"
    assert path.read_text() == "User edited note"
    assert broken.read_text() == "User's incomplete skill"


def test_reports_are_deduplicated_preserved_and_loaded_after_restart(settings: Settings) -> None:
    runtime = Runtime(settings)
    reports = runtime.workspace.reports
    identity = reports.save("latest", "# Useful finding\n\nEvidence-backed result.")
    assert reports.save("latest", "# Useful finding\n\nEvidence-backed result.") == identity
    assert len(reports.paths()) == 1
    assert identity in Runtime(settings).workspace.recent_reports
    path = reports.root / identity
    path.write_text("Manually edited report", encoding="utf-8")
    with pytest.raises(ValueError, match="overwrite"):
        reports.save("latest", "# Useful finding\n\nEvidence-backed result.")
    assert path.read_text() == "Manually edited report"


def test_long_running_workspace_keeps_all_reports_and_bounds_loaded_content(
    settings: Settings,
) -> None:
    root = settings.project / "reports"
    root.mkdir()
    (root / "not-a-report.md").mkdir()
    for index in range(1001):
        (root / f"report-{index}.md").write_text(f"Finding {index}", encoding="utf-8")
    workspace = Runtime(settings).workspace
    assert workspace.status()["reports"] == 1001
    assert len(workspace.recent_reports) == 3
    assert workspace.reports.read("report-0.md") == "Finding 0"


def test_graph_stores_typed_relationships_with_provenance_across_restarts(db: Database) -> None:
    graph = KnowledgeGraph(db)
    with pytest.raises(ValueError, match="disabled"):
        graph.link("MCP", "enables", "Tool Access", "user")
    graph.enable(True)
    graph.node("MCP", "technology")
    graph.link("MCP", "enables", "Tool Access", "https://example.com/mcp")
    graph.link("mcp", "enables", "Tool Access", "https://example.com/mcp")
    rows = KnowledgeGraph(Database(db.path)).search("Tool Access")
    assert len(rows) == 1
    assert rows[0]["subject"] == "MCP"
    assert rows[0]["subject_kind"] == "technology"
    assert rows[0]["object_kind"] == "concept"
    assert rows[0]["source"] == "https://example.com/mcp"
    graph.enable(False)
    assert len(db.rows("SELECT * FROM knowledge_edges")) == 1
    graph.enable(True)
    assert len(graph.search()) == 1
    with pytest.raises(ValueError):
        graph.node("Invalid", "document")
    with pytest.raises(ValueError):
        graph.link("MCP", "enables", "Tool Access", "https://user:pass@example.com/")


def test_distributed_skills_have_required_sections_and_registered_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AI_AGENT_CONFIG", raising=False)
    root = Path(__file__).resolve().parents[1]
    skills = Skills(root / "skills")
    expected = {
        "latest-news",
        "latest-features",
        "trend-analysis",
        "industry-patterns",
        "model-comparison",
        "context-engineering",
        "memory-systems",
        "knowledge-graphs",
        "mcp-ecosystem",
        "autonomous-systems",
        "evaluation-frameworks",
        "learning-roadmap",
    }
    assert expected <= skills.items.keys()
    settings = Settings(root, tmp_path / "data")
    registered = {s.name for s in settings.sources()}
    for skill in skills.items.values():
        assert set(skill.sources) <= registered


def test_central_sources_extend_but_do_not_replace_configuration(settings: Settings) -> None:
    root = settings.project
    (root / "SOURCES.md").write_text(
        "<!-- sources:start -->\n| Name | Kind | URL |\n|---|---|---|\n"
        "| test | news | https://example.com/additional/ |\n"
        "| groq | news | https://example.com/groq/ |\n<!-- sources:end -->",
        encoding="utf-8",
    )
    (root / "config").mkdir()
    config = root / "config" / "sources.toml"
    config.write_text(
        '[[sources]]\nname="test"\nkind="news"\nurl="https://example.com/original/"\n',
        encoding="utf-8",
    )
    original = config.read_bytes()
    sources = {s.name: s for s in settings.sources()}
    assert sources["test"].url == "https://example.com/original/"
    assert sources["groq"].url == "https://example.com/groq/"
    assert config.read_bytes() == original


def test_report_directory_cannot_escape_workspace(tmp_path: Path) -> None:
    root, outside = tmp_path / "workspace", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    try:
        (root / "reports").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation requires OS permission")
    with pytest.raises(ValueError, match="escapes"):
        Reports(root).save("latest", "do not write outside")
    assert not list(outside.iterdir())
