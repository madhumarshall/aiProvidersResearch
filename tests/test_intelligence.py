import io
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from rich.console import Console

from ai_architect.agents.learning import Learning
from ai_architect.cli.app import Application, interactive
from ai_architect.config.settings import Settings, Source
from ai_architect.mcp.client import MCPClient
from ai_architect.memory.session import Message
from ai_architect.models.provider import Delta, ProviderError
from ai_architect.storage.database import Database
from ai_architect.tools.metrics import Metrics
from ai_architect.workspace.files import Skill
from ai_architect.workspace.intelligence import Intelligence


def test_research_aliases_cover_provider_enterprise_and_examples(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    service = Intelligence(app.runtime.workspace, app.runtime.db)

    assert {skill.name for skill in service.skills_for("/providers")} == {
        "ai-guide",
        "latest-features",
        "api-guide",
    }
    assert {skill.name for skill in service.skills_for("/enterprise")} == {
        "enterprise-ai",
        "industry-patterns",
        "evaluation-frameworks",
    }
    assert {skill.name for skill in service.skills_for("/examples")} == {
        "reference-examples",
        "api-guide",
    }


def snapshot(db: Database, source: Source, content: str = "Verified public evidence") -> None:
    db.execute(
        "INSERT OR REPLACE INTO snapshots VALUES (?,?,?,?,?)",
        (source.name, source.url, "hash", content, datetime.now(UTC).isoformat()),
    )


def observed_change(db: Database, source: Source, number: int) -> None:
    db.execute(
        "INSERT INTO changes(source,url,at,old_hash,new_hash,diff) VALUES (?,?,?,?,?,?)",
        (
            source.name,
            source.url,
            datetime.now(UTC).isoformat(),
            f"old-{number}",
            f"new-{number}",
            f"--- previous\n+++ current\n+Observed feature {number}",
        ),
    )


def test_startup_delivery_checkpoint_survives_restarts_without_skipping_changes(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    source = app.runtime.workspace.sources[0]
    for number in range(13):
        observed_change(app.runtime.db, source, number)
    service = Intelligence(app.runtime.workspace, app.runtime.db)
    first = service.startup("first")
    assert first["first_session"] and len(first["new_since_last_session"]) == 10
    assert first["more_unseen_changes"] == 3
    assert "baseline" in service.render_startup(first)
    assert not app.runtime.db.rows(
        "SELECT key FROM workspace_state WHERE key='intelligence_last_seen'"
    )
    retry = Intelligence(app.runtime.workspace, app.runtime.db).startup("retry")
    assert retry["new_since_last_session"] == first["new_since_last_session"]
    service.acknowledge(first["brief_id"])
    second = service.startup("second")
    assert not second["first_session"]
    assert len(second["new_since_last_session"]) == 3
    assert second["more_unseen_changes"] == 0
    service.acknowledge(second["brief_id"])
    service.acknowledge(
        retry["brief_id"]
    )  # An older concurrent session must not rewind the cursor.
    assert service.startup("third")["new_since_last_session"] == []
    assert service.startup("first")["brief_id"] == first["brief_id"]
    with pytest.raises(ValueError, match="not found"):
        service.acknowledge("f" * 64)
    assert service.startup("fourth")["new_since_last_session"] == []
    assert not app.runtime.workspace.reports.paths()


def test_personalized_learning_uses_saved_interests_and_preserves_progress(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    app.runtime.memory.remember("interests", "focus", "Context engineering")
    learning = Learning(app.runtime.db)
    for topic in ("llms", "rag", "mcp", "agentic-ai"):
        learning.complete(topic)
    before = learning.completed()
    result = Intelligence(app.runtime.workspace, app.runtime.db).personalization()
    assert result["interests"] == ["context engineering"]
    assert result["learning"]["topic"] == "context-engineering"
    assert "context engineering" in result["learning"]["why"]
    assert result["learning"]["estimated_effort"] and result["learning"]["experiment"]
    assert learning.completed() == before


@pytest.mark.parametrize("interest", ["Knowledge Graphs", "knowledge-graphs", "knowledge graph"])
def test_knowledge_graph_learning_recognizes_saved_variants(
    settings: Settings, interest: str
) -> None:
    app = Application(settings, Console(file=io.StringIO()))
    app.runtime.memory.remember("interests", "focus", interest)
    learning = Learning(app.runtime.db)
    learning.complete("llms")
    learning.complete("rag")
    personal = Intelligence(app.runtime.workspace, app.runtime.db).personalization()
    assert personal["interests"] == ["knowledge graphs"]
    assert personal["learning"]["topic"] == "knowledge-graphs"
    assert learning.completed() == {"llms", "rag"}


async def test_startup_context_contains_all_changes_before_acknowledgement(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    for number in range(10):
        observed_change(app.runtime.db, app.runtime.workspace.sources[0], number)
    app.runtime.db.execute("UPDATE changes SET diff=diff || ?", ("a" * 300,))
    expected = Intelligence(app.runtime.workspace, app.runtime.db).startup(app.runtime.session.id)

    class Model:
        async def stream(self, messages: list[Message]) -> AsyncIterator[Delta]:
            assert json.dumps(expected["new_since_last_session"]) in messages[0].content
            assert "Source coverage" in messages[-1].content
            assert not app.runtime.db.rows(
                "SELECT key FROM workspace_state WHERE key='intelligence_last_seen'"
            )
            yield Delta("Evidence-backed brief.")

    app.runtime.provider_factory = lambda: Model()
    await app.startup_brief()
    assert app.runtime.db.rows("SELECT key FROM workspace_state WHERE key='intelligence_last_seen'")
    assert "Recommended Learning" in app.console.file.getvalue()
    assert not app.runtime.workspace.reports.paths()


async def test_oversized_startup_changes_are_not_silently_truncated_or_acknowledged(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    app.settings.profile.context_chars = 8000
    for number in range(10):
        observed_change(app.runtime.db, app.runtime.workspace.sources[0], number)
    app.runtime.db.execute("UPDATE changes SET diff=diff || ?", ("a" * 300,))

    def forbidden() -> None:
        pytest.fail("Oversized change context must fail before model synthesis")

    app.runtime.provider_factory = forbidden
    with pytest.raises(ValueError, match="context budget"):
        await app.startup_brief()
    assert not app.runtime.db.rows(
        "SELECT key FROM workspace_state WHERE key='intelligence_last_seen'"
    )
    assert app.runtime.session.messages == []


async def test_failed_startup_synthesis_does_not_consume_unseen_updates(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    observed_change(app.runtime.db, app.runtime.workspace.sources[0], 1)

    class Failed:
        async def stream(self, messages: list[Message]) -> AsyncIterator[Delta]:
            yield Delta("Incomplete brief")
            raise RuntimeError("interrupted")

    app.runtime.provider_factory = lambda: Failed()
    with pytest.raises(RuntimeError, match="interrupted"):
        await app.startup_brief()
    service = Intelligence(app.runtime.workspace, app.runtime.db)
    assert len(service.startup("retry-after-failure")["new_since_last_session"]) == 1
    assert not app.runtime.db.rows(
        "SELECT key FROM workspace_state WHERE key='intelligence_last_seen'"
    )
    assert app.runtime.session.messages == []
    assert not app.runtime.workspace.reports.paths()


async def test_interactive_startup_displays_a_local_brief_before_any_question(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ai_architect.cli.app as cli

    output = io.StringIO()
    app = Application(settings, Console(file=output, force_terminal=True))

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("An empty workspace startup must not call a model or fetch")

    app.runtime.provider_factory = forbidden
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("ai_architect.tools.web.WebFetcher.fetch", forbidden)

    class Prompt:
        async def prompt_async(self, text: str) -> str:
            assert "AI INTELLIGENCE BRIEF" in output.getvalue()
            assert "Recommended Learning" in output.getvalue()
            raise EOFError

    monkeypatch.setattr(cli, "PromptSession", lambda **kwargs: Prompt())
    await interactive(app)
    assert app.runtime.db.rows("SELECT key FROM workspace_state WHERE key='intelligence_last_seen'")
    assert not (settings.project / "reports").exists()
    assert not (settings.project / "skills").exists()
    assert not (settings.project / "config").exists()


async def test_discovery_and_howto_reuse_skills_and_teach_practical_usage(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    extra = Source(name="pydantic-ai", kind="news", url="https://example.com/pydantic/")
    app.runtime.workspace.sources.append(extra)
    snapshot(app.runtime.db, extra, "PydanticAI verified release evidence")
    messages_seen = []

    class Model:
        async def stream(self, messages: list[Message]) -> AsyncIterator[Delta]:
            messages_seen.append(messages)
            yield Delta("Practical evidence-backed explanation.")

    app.runtime.provider_factory = lambda: Model()
    app.save_report = lambda command, text: None
    for command in ("/discover --cached", "/howto Copilot CLI --cached"):
        await app.dispatch(command)
    assert "PydanticAI" in messages_seen[0][0].content
    assert "whether I should care" in messages_seen[0][-1].content
    assert "Claude Code" in messages_seen[1][-1].content
    assert "lesser-known features" in messages_seen[1][0].content
    assert "Recommended Learning" in app.console.file.getvalue()


def test_incremental_refresh_is_bounded_and_reuses_fresh_snapshots(settings: Settings) -> None:
    app = Application(settings, Console(file=io.StringIO()))
    workspace = app.runtime.workspace
    sources = [
        Source(name=f"news-{i}", kind="news", url=f"https://example.com/{i}/") for i in range(5)
    ]
    workspace.sources = sources
    skill = Skill("test", "", tuple(s.name for s in sources))
    service = Intelligence(workspace, app.runtime.db)
    calls = []

    def refresh(source: Source) -> dict[str, str]:
        calls.append(source.name)
        snapshot(app.runtime.db, source)
        return {"status": "baseline"}

    service.research.refresh = refresh
    first = service.prepare([skill], refresh=True)
    assert len(calls) == 3
    assert sum(r["status"] == "missing" for r in first.coverage) == 2
    assert "only a baseline" in first.evidence
    second = service.prepare([skill], refresh=True)
    assert len(calls) == 5
    assert all(r["status"] == "recent" for r in second.coverage)
    service.prepare([skill], refresh=False)
    assert len(calls) == 5


def test_retrying_a_startup_receipt_does_not_refresh_more_sources(settings: Settings) -> None:
    app = Application(settings, Console(file=io.StringIO()))
    app.runtime.workspace.sources = [
        Source(name=f"news-{i}", kind="news", url=f"https://example.com/{i}/") for i in range(5)
    ]
    service = Intelligence(app.runtime.workspace, app.runtime.db)
    calls = []

    def refresh(source: Source) -> dict[str, str]:
        calls.append(source.name)
        snapshot(app.runtime.db, source)
        return {"status": "baseline"}

    service.research.refresh = refresh
    first = service.startup("first", refresh=True)
    assert len(calls) == 3
    assert service.startup("first", refresh=True)["brief_id"] == first["brief_id"]
    assert len(calls) == 3
    service.startup("second", refresh=True)
    assert len(calls) == 5


def test_failed_refresh_does_not_destroy_old_evidence_or_starve_other_sources(
    settings: Settings,
) -> None:
    app = Application(settings, Console(file=io.StringIO()))
    workspace = app.runtime.workspace
    sources = [
        Source(name=f"news-{i}", kind="news", url=f"https://example.com/{i}/") for i in range(4)
    ]
    workspace.sources = sources
    for source in sources:
        snapshot(app.runtime.db, source, "preserved")
    old = (datetime.now(UTC) - timedelta(days=8)).isoformat()
    app.runtime.db.execute("UPDATE snapshots SET checked_at=?", (old,))
    skill = Skill("test", "", tuple(s.name for s in sources))
    service = Intelligence(workspace, app.runtime.db)
    calls = []

    def fail(source: Source) -> dict[str, str]:
        calls.append(source.name)
        raise OSError("private detail must not be copied")

    service.research.refresh = fail
    first = service.prepare([skill], refresh=True)
    assert len(calls) == 3
    assert len(first.issues) == 3
    assert all("private detail" not in issue for issue in first.issues)
    service.prepare([skill], refresh=True)
    assert calls == ["news-0", "news-1", "news-2", "news-3"]
    assert all(r["content"] == "preserved" for r in app.runtime.db.rows("SELECT * FROM snapshots"))
    assert all(r["success"] == 0 for r in app.runtime.db.rows("SELECT success FROM metrics"))


@pytest.fixture
def intelligence_app(settings: Settings) -> Application:
    root = settings.project
    skill_root = Path(__file__).resolve().parents[1] / "skills"
    for path in skill_root.glob("*/SKILL.md"):
        destination = root / "skills" / path.parent.name / "SKILL.md"
        destination.parent.mkdir(parents=True)
        destination.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    app = Application(settings, Console(file=io.StringIO(), width=120))
    names = {
        name for skill in app.runtime.workspace.skills.items.values() for name in skill.sources
    }
    sources = [
        Source(name=name, kind="news", url=f"https://example.com/{name}/") for name in sorted(names)
    ]
    app.runtime.workspace.sources = sources
    for source in sources:
        snapshot(app.runtime.db, source)
    return app


async def test_intelligence_commands_execute_skills_and_persist_reports(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    messages_seen = []

    class Model:
        async def stream(self, messages: list[Message]) -> AsyncIterator[Delta]:
            messages_seen.append(messages)
            assert "workspace_skill_policy" in messages[0].content
            yield Delta("Evidence-backed finding: https://example.com/mcp/")

    app.runtime.provider_factory = lambda: Model()
    # Keep test-only source routing after report reloads, without changing user config.
    original_reload = app.runtime.workspace.reload
    sources = app.runtime.workspace.sources

    def reload() -> None:
        original_reload()
        app.runtime.workspace.sources = sources

    app.runtime.workspace.reload = reload
    for command in (
        "/latest --cached",
        "/latestnews --cached",
        "/latestfeatures --cached",
        "/trends --cached",
        "/whatmatters --cached",
        "/industry --cached",
        "/compare LangGraph versus Semantic Kernel --cached",
        "/skill memory-systems Explain consolidation --cached",
    ):
        await app.dispatch(command)
    assert len(messages_seen) == 8
    assert any("at most FIVE" in turn.content for turn in messages_seen[4])
    assert len(app.runtime.workspace.reports.paths()) == 8
    assert "Report saved:" in app.console.file.getvalue()
    await app.dispatch("/learn complete llms")
    await app.dispatch("/next")
    await app.dispatch("/skill learning-roadmap")
    assert "Action: /learn explain rag" in app.console.file.getvalue()
    assert len(app.runtime.workspace.reports.paths()) == 9
    restarted = Application(app.settings, Console(file=io.StringIO()))
    assert len(restarted.runtime.workspace.report_paths) == 9
    assert restarted.runtime.db.rows("SELECT topic FROM learning")[0]["topic"] == "llms"
    await restarted.dispatch("/reports list")
    await restarted.dispatch("/workspace reload")


async def test_missing_evidence_returns_a_degraded_latest_report_without_a_model(
    intelligence_app: Application,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = intelligence_app
    app.runtime.db.execute("DELETE FROM snapshots")

    def forbidden() -> None:
        pytest.fail("No source evidence: model must not be called")

    app.runtime.provider_factory = forbidden
    await app.dispatch("/latest --cached")
    output = app.console.file.getvalue()
    assert "Degraded Intelligence Report" in output
    assert "What changed?" in output
    assert "Why does it matter?" in output
    assert "How do experts use it?" in output
    assert "What should I do next?" in output
    assert len(app.runtime.workspace.reports.paths()) == 1
    with pytest.raises(ValueError, match="not both"):
        await app.dispatch("/latest --cached --refresh")


async def test_provider_failure_uses_cached_evidence_and_stored_fallback(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    source = app.runtime.workspace.sources[0]
    snapshot(app.runtime.db, source, "Stored product evidence")

    def unavailable() -> None:
        raise ProviderError("provider offline")

    app.runtime.provider_factory = unavailable
    await app.dispatch("/latestfeatures --cached")
    output = app.console.file.getvalue()
    assert "Degraded Intelligence Report" in output
    assert "provider offline" not in output
    assert "configured model provider was unavailable" in output
    assert len(app.runtime.workspace.reports.paths()) == 1


def test_every_skill_inherits_resilient_four_question_output_contract(
    intelligence_app: Application,
) -> None:
    policy = Intelligence.policy(list(intelligence_app.runtime.workspace.skills.items.values()))
    assert "what changed" in policy.lower()
    assert "why it matters" in policy.lower()
    assert "expert use" in policy.lower()
    assert "next action" in policy.lower()
    assert "tool failures" in policy.lower()


async def test_startup_provider_failure_still_delivers_local_brief(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    observed_change(app.runtime.db, app.runtime.workspace.sources[0], 1)

    class Unavailable:
        async def stream(self, messages: list[Message]) -> AsyncIterator[Delta]:
            if messages:
                raise ProviderError("provider offline")
            yield Delta("")

    app.runtime.provider_factory = lambda: Unavailable()
    await app.startup_brief()
    output = app.console.file.getvalue()
    assert "AI INTELLIGENCE BRIEF" in output
    assert "What Matters" in output
    assert app.runtime.db.rows(
        "SELECT key FROM workspace_state WHERE key='intelligence_last_seen'"
    )


async def test_direct_skill_slash_commands_use_existing_skill_workflows(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    app.intelligence = AsyncMock()
    await app.dispatch("/api-guide Explain Claude tool calling --cached")
    app.intelligence.assert_awaited_once_with(
        "/skill", "api-guide Explain Claude tool calling --cached"
    )


async def test_failed_synthesis_does_not_save_a_partial_report(
    intelligence_app: Application,
) -> None:
    class Interrupted:
        async def stream(self, messages: list[Message]) -> AsyncIterator[Delta]:
            yield Delta("Unfinished finding")
            raise RuntimeError("interrupted")

    app = intelligence_app
    app.runtime.provider_factory = lambda: Interrupted()
    with pytest.raises(RuntimeError, match="interrupted"):
        await app.dispatch("/latestnews --cached")
    assert not app.runtime.workspace.reports.paths()
    assert app.runtime.session.messages == []


async def test_graph_commands_preserve_quoted_relationship_names_and_restart_state(
    settings: Settings,
) -> None:
    app = Application(settings, Console(file=io.StringIO()))
    await app.dispatch("/graph enable")
    await app.dispatch('/graph node "MCP" technology')
    await app.dispatch('/graph link "MCP" enables "Tool Access" user')
    await app.dispatch('/graph show "Tool Access"')
    assert '"subject": "MCP"' in app.console.file.getvalue()
    restarted = Application(settings, Console(file=io.StringIO()))
    assert restarted.runtime.workspace.graph.search("MCP")[0]["object"] == "Tool Access"
    await restarted.dispatch("/graph disable")
    assert restarted.runtime.db.rows("SELECT COUNT(*) AS n FROM knowledge_edges")[0]["n"] == 1


def test_briefing_budget_never_silently_excludes_sources_from_coverage(
    intelligence_app: Application,
) -> None:
    app = intelligence_app
    skill = app.runtime.workspace.skills.get("latest-news")
    result = Intelligence(app.runtime.workspace, app.runtime.db).prepare(
        [skill], refresh=False, budget=1000
    )
    assert len(result.evidence) <= 1000
    included = [row for row in result.coverage if row["included_in_briefing"]]
    assert 0 < len(included) < len(result.coverage)
    for row in included:
        assert row["url"] in result.evidence


def test_research_mcp_policy_preserves_configuration_and_excludes_enterprise_servers(
    db: Database,
    tmp_path: Path,
) -> None:
    config = tmp_path / "mcp.toml"
    config.write_text(
        '[servers.jira]\ncommand="do-not-execute"\n'
        '[servers.github]\ncommand="do-not-execute"\n'
        '[servers.custom-browser]\ncommand="do-not-execute"\ncategory="browser"\n'
        '[servers.filesystem]\ncommand="do-not-execute"\n',
        encoding="utf-8",
    )
    original = config.read_bytes()
    client = MCPClient(config, Metrics(db), research_only=True)
    assert list(client.servers) == ["filesystem", "github", "custom-browser"]
    assert client.excluded == ["jira"]
    with pytest.raises(ValueError, match="Unknown"):
        client.server("jira")
    assert config.read_bytes() == original
    assert "jira" in MCPClient(config, Metrics(db)).servers
