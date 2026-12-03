import json
import os
import shlex
import shutil
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent

from ai_architect.bridge import launcher
from ai_architect.bridge.server import ResearchBridge, ToolProfile
from ai_architect.config.settings import Settings
from ai_architect.models.provider import HTTPProvider
from ai_architect.tools.web import WebFetcher


def install_skills(root: Path) -> None:
    directory = root / "skills" / "latest-news"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        "## Purpose\nFind AI news\n## Sources\n## Workflow\nCheck evidence dates.\n"
        "## Tools\nCached evidence\n## Output format\nCited findings.",
        encoding="utf-8",
    )


def test_startup_packet_fits_bridge_budget_with_full_source_registry(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(__file__).resolve().parents[1]
    sources = Settings(project=root, home=settings.home / "registry").sources()
    monkeypatch.setattr(settings, "sources", lambda: sources)
    bridge = ResearchBridge(settings)
    now = datetime.now(UTC).isoformat()
    for source in sources:
        bridge.runtime.db.execute(
            "INSERT INTO snapshots VALUES (?,?,?,?,?)",
            (source.name, source.url, "hash", "Public evidence " * 200, now),
        )
    for number in range(10):
        bridge.runtime.db.execute(
            "INSERT INTO changes(source,url,at,old_hash,new_hash,diff) VALUES (?,?,?,?,?,?)",
            (sources[0].name, sources[0].url, now, "old", f"new-{number}", "+" + "a" * 1000),
        )
    response = bridge._guard(bridge.startup_briefing)(session_id="bounded")
    packet = json.loads(response)
    assert len(response) <= 24000
    assert len(packet["coverage"]) == len(sources)
    assert len(packet["new_since_last_session"]) == 10
    assert not bridge.runtime.db.rows(
        "SELECT key FROM workspace_state WHERE key='intelligence_last_seen'"
    )


@pytest.mark.parametrize("profile", ["lean", "read", "full"])
async def test_real_stdio_bridge_handshake_and_tool_scopes(
    settings: Settings,
    profile: ToolProfile,
) -> None:
    install_skills(settings.project)
    (settings.project / "MEMORY.md").write_text("Existing shared note", encoding="utf-8")
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    arguments = [
        "-m",
        "ai_architect.bridge",
        "serve",
        "--workspace",
        str(settings.project),
        "--tool-profile",
        profile,
    ]
    if profile == "full":
        arguments.append("--allow-writes")
    executable = sys.executable
    if profile == "lean":
        bash = shutil.which("bash")
        assert bash, "Bridge integration requires Bash, as documented"
        executable = bash
        arguments = [
            str(Path(__file__).resolve().parents[1] / "ai-agent"),
            "bridge",
            *arguments[2:],
        ]
    params = StdioServerParameters(
        command=executable,
        args=arguments,
        env=environment,
    )
    async with (
        stdio_client(params) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = await session.list_tools()
        names = {tool.name for tool in tools.tools}
        expected = {
            "workspace_context",
            "skills_search",
            "skill_load",
            "memory_search",
            "reports_list",
            "report_read",
            "intelligence_briefing",
            "learning_next",
            "docs_search",
            "startup_briefing",
            "briefing_seen",
            "skill_latest_news",
        }
        if profile != "lean":
            expected |= {"graph_search", "usage_summary"}
        if profile == "full":
            expected |= {"remember", "report_save", "learning_complete", "graph_link"}
        assert names == expected
        if profile == "lean":
            assert len(json.dumps([tool.model_dump() for tool in tools.tools])) < 12000
        result = await session.call_tool("workspace_context", {})
        assert not result.isError
        assert isinstance(result.content[0], TextContent)
        assert "Existing shared note" in result.content[0].text
        prepared = await session.call_tool("startup_briefing", {"session_id": "stdio-start"})
        assert not prepared.isError
        assert isinstance(prepared.content[0], TextContent)
        packet = json.loads(prepared.content[0].text)
        assert packet["first_session"] and "learning" in packet["personalization"]
        acknowledged = await session.call_tool("briefing_seen", {"brief_id": packet["brief_id"]})
        assert not acknowledged.isError
        denied = await session.call_tool("startup_briefing", {"refresh": True})
        assert denied.isError
        loaded = await session.call_tool("skill_load", {"name": "latest-news"})
        assert not loaded.isError
        executed = await session.call_tool("skill_latest_news", {"task": "OpenAI updates"})
        assert not executed.isError
        assert isinstance(executed.content[0], TextContent)
        assert json.loads(executed.content[0].text)["skill"] == "latest-news"
        persistence = await session.call_tool(
            "remember", {"category": "projects", "key": "bad", "value": "must not save"}
        )
        assert bool(persistence.isError) == (profile != "full")
        if profile == "full":
            report = await session.call_tool(
                "report_save", {"kind": "latestnews", "text": "Verified report"}
            )
            assert not report.isError
            assert (settings.project / "reports").is_dir()
        network = await session.call_tool(
            "intelligence_briefing", {"kind": "latestnews", "refresh": True}
        )
        assert network.isError
        assert (await session.call_tool("skill_latest_news", {"refresh": True})).isError
        traversal = await session.call_tool("skill_load", {"name": "../../MEMORY.md"})
        assert traversal.isError


def test_bridge_reuses_state_and_never_calls_models_or_network_by_default(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_skills(settings.project)

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("The native host supplies its model; cached bridge must stay offline")

    monkeypatch.setattr(HTTPProvider, "stream", forbidden)
    monkeypatch.setattr(WebFetcher, "fetch", forbidden)
    bridge = ResearchBridge(settings, "full", allow_writes=True)
    bridge.remember("preferences", "format", "simple-examples")
    report_id = json.loads(bridge.report_save("latestnews", "Completed finding"))["report_id"]
    assert (
        json.loads(bridge.report_save("latestnews", "Completed finding"))["report_id"] == report_id
    )
    resumed = ResearchBridge(settings)
    assert "simple-examples" in resumed.memory_search()
    assert "Completed finding" in resumed.report_read(report_id)
    assert "workflow" in resumed.intelligence_briefing("latestnews")
    assert not json.loads(resumed.workspace_context())["status"]["startup_network"]
    with pytest.raises(ValueError, match="requires"):
        resumed.intelligence_briefing("latestnews", refresh=True)
    with pytest.raises(ValueError, match="Persistence"):
        resumed.remember("preferences", "format", "changed")
    with pytest.raises(ValueError, match="--allow-network"):
        bridge.intelligence_briefing("latestnews", refresh=True)
    assert "simple-examples" in resumed.memory_search()
    with pytest.raises(ValueError, match="No existing"):
        ResearchBridge(settings, "read").docs_search("MCP")
    (settings.data / "chroma").mkdir()
    (settings.data / "chroma" / "chroma.sqlite3").touch()
    with pytest.raises(ValueError, match="incomplete"):
        ResearchBridge(settings, "read").docs_search("MCP")
    assert not (settings.home / "models").exists()


@pytest.mark.parametrize(
    ("profile", "writes", "network"),
    [("lean", True, False), ("read", False, True), ("full", False, True)],
)
def test_invalid_capability_combinations_fail(
    settings: Settings, profile: str, writes: bool, network: bool
) -> None:
    with pytest.raises(ValueError):
        launcher.server_entry(settings, profile, writes, network)


def test_native_session_configs_are_local_and_do_not_rewrite_instructions(
    settings: Settings,
) -> None:
    path = settings.project / "AGENTS.md"
    path.write_text("Preserve my instructions", encoding="utf-8")
    flags = launcher.configure("copilot", settings, "lean", False, False)
    config = Path(flags[1][1:])
    assert flags[0] == "--additional-mcp-config"
    assert config.is_relative_to(settings.home)
    assert json.loads(config.read_text())["mcpServers"]["ai_research"]["args"][:3] == [
        "-m",
        "ai_architect.bridge",
        "serve",
    ]
    assert json.loads(config.read_text())["mcpServers"]["ai_research"]["disableToolCache"]
    before = config.stat().st_mtime_ns
    assert launcher.configure("copilot", settings, "lean", False, False) == flags
    assert config.stat().st_mtime_ns == before
    assert "--strict-mcp-config" in launcher.configure("claude", settings, "read", False, False)
    unicode_settings = Settings(settings.project / "Research \U0001f916")
    codex = launcher.configure("codex", unicode_settings, "read", False, False)
    combined = "\n".join(codex[index] for index in range(1, len(codex), 2))
    parsed = tomllib.loads(combined)
    assert parsed["mcp_servers"]["ai_research"]["args"][2] == "serve"
    assert parsed["mcp_servers"]["ai_research"]["env"]["PYTHONPATH"] == str(
        unicode_settings.project / "src"
    )
    assert path.read_text() == "Preserve my instructions"
    assert not (settings.project / ".mcp.json").exists()


def test_gemini_registration_preserves_existing_settings_and_refuses_collisions(
    settings: Settings,
) -> None:
    path = settings.project / ".gemini" / "settings.json"
    path.parent.mkdir()
    path.write_text('{"general":{"vimMode":true},"mcpServers":{"other":{"command":"trusted"}}}')
    launcher.configure("gemini", settings, "lean", False, False)
    data = json.loads(path.read_text())
    assert data["general"]["vimMode"]
    assert data["mcpServers"]["other"] == {"command": "trusted"}
    before = path.read_bytes()
    launcher.configure("gemini", settings, "lean", False, False)
    assert path.read_bytes() == before
    data["mcpServers"]["ai_research"] = {"command": "not-owned"}
    path.write_text(json.dumps(data))
    before = path.read_bytes()
    with pytest.raises(ValueError, match="owned"):
        launcher.configure("gemini", settings, "lean", False, False)
    assert path.read_bytes() == before
    path.write_text("{invalid JSON")
    with pytest.raises(json.JSONDecodeError):
        launcher.configure("gemini", settings, "lean", False, False)
    assert path.read_text() == "{invalid JSON"


def test_launch_checks_capabilities_and_keeps_native_approval_defaults(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(launcher, "native_invocation", lambda cli, args: [cli, *args])
    monkeypatch.setattr(
        launcher.subprocess,
        "run",
        Mock(
            return_value=Mock(
                returncode=0, stdout="--additional-mcp-config --interactive", stderr=""
            )
        ),
    )
    start = Mock(return_value=0)
    monkeypatch.setattr(launcher.subprocess, "call", start)
    monkeypatch.setattr(
        launcher, "probe_bridge", AsyncMock(return_value={"ready": True, "tools": []})
    )
    assert launcher.launch("copilot", settings, "lean", False, False) == 0
    arguments = start.call_args.args[0]
    assert arguments[:2] == ["copilot", "--additional-mcp-config"]
    assert "--allow-all" not in arguments
    assert start.call_args.kwargs["cwd"] == settings.project
    assert start.call_args.kwargs["env"]["MSYS2_ARG_CONV_EXCL"] == "*"
    assert "--interactive" in arguments
    assert "startup_briefing" in arguments[-1] and "briefing_seen" in arguments[-1]
    assert "refresh=false" in arguments[-1]


def test_native_invocation_quotes_shell_metacharacters_on_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(launcher.shutil, "which", lambda name: "/installed/" + name)
    monkeypatch.setenv("AI_RESEARCH_BASH", r"C:\Git\usr\bin\bash.exe")
    arguments = ["--additional-mcp-config", r"@C:\Research & Notes\configuration.json"]
    command = launcher.native_invocation("copilot", arguments)
    if os.name == "nt":
        assert shlex.split(command[-1]) == ["exec", "copilot", *arguments]
    else:
        assert command == ["/installed/copilot", *arguments]


def test_unsupported_host_flags_do_not_write_configuration(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(launcher, "native_invocation", lambda cli, args: [cli, *args])
    monkeypatch.setattr(
        launcher.subprocess,
        "run",
        Mock(return_value=Mock(returncode=0, stdout="old CLI without MCP support", stderr="")),
    )
    with pytest.raises(ValueError, match="required"):
        launcher.launch("copilot", settings, "lean", False, False)
    assert not (settings.home / "bridge").exists()


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        (["", ""], ["launch", "--cli", "copilot"]),
        (["2", "2"], ["launch", "--cli", "claude", "--tool-profile", "full", "--allow-writes"]),
        (
            ["3", "3"],
            [
                "launch",
                "--cli",
                "codex",
                "--tool-profile",
                "full",
                "--allow-writes",
                "--allow-network",
            ],
        ),
        (["4"], ["groq"]),
        (["5", "1"], ["launch", "--cli", "gemini"]),
        (["6"], ["standalone"]),
    ],
)
def test_provider_menu_routes_without_an_implicit_local_model(
    answers: list[str],
    expected: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inputs = iter(answers)
    monkeypatch.setattr("builtins.input", lambda prompt: next(inputs))
    assert launcher.menu() == expected


def test_groq_launch_uses_only_its_profile_and_requires_credentials(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = settings.project / "config" / "profiles.toml"
    config.parent.mkdir()
    config.write_text(
        '[profiles.groq]\nprovider="groq"\nmodel="test-model"\napi_key_env="GROQ_API_KEY"\n',
        encoding="utf-8",
    )
    start = Mock(return_value=0)
    monkeypatch.setattr(launcher.subprocess, "call", start)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    args = ["groq", "--workspace", str(settings.project)]
    assert launcher.main(args) == 1
    start.assert_not_called()
    monkeypatch.setenv("GROQ_API_KEY", "TEST_ONLY")
    assert launcher.main(args) == 0
    assert start.call_args.args[0] == [
        sys.executable,
        "-m",
        "ai_architect",
        "--project",
        str(settings.project),
        "--profile",
        "groq",
    ]
    assert start.call_args.kwargs["cwd"] == settings.project


def test_default_bash_entry_opens_menu_not_standalone_model() -> None:
    result = launcher.subprocess.run(
        [shutil.which("bash") or "bash", "./ai-agent"],
        cwd=Path(__file__).resolve().parents[1],
        input="invalid\n",
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1
    assert all(
        f"{number}) {cli}" in result.stdout
        for number, cli in enumerate(("copilot", "claude", "codex", "groq"), 1)
    )
    assert "ai-agent >" not in result.stdout
    assert "Waiting for model" not in result.stdout


async def test_direct_copilot_config_starts_portable_bridge(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(root)
    # Keep private profile state out of the checkout during the protocol test.
    monkeypatch.setenv("AI_AGENT_HOME", str(tmp_path / "state"))
    data = json.loads((root / ".github" / "mcp.json").read_text())
    entry = data["mcpServers"]["ai_research"]
    assert entry["disableToolCache"]
    params = StdioServerParameters(
        command=entry["command"],
        args=entry["args"],
        cwd=entry["cwd"].replace("${COPILOT_SESSION_CWD}", str(root)),
        env=os.environ.copy(),
    )
    async with (
        stdio_client(params) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        names = {tool.name for tool in (await session.list_tools()).tools}
        assert "workspace_context" in names
        assert "remember" not in names
        context = await session.call_tool("workspace_context", {})
        assert not context.isError
        assert isinstance(context.content[0], TextContent)
        assert "AI Intelligence Workspace" in context.content[0].text
        skill = await session.call_tool("skill_load", {"name": "api-guide"})
        assert not skill.isError
        result = await session.call_tool("skill_latest_features", {"task": "Claude updates"})
        assert not result.isError
        assert isinstance(result.content[0], TextContent)
        assert json.loads(result.content[0].text)["skill"] == "latest-features"


@pytest.mark.skipif(not shutil.which("copilot"), reason="Copilot CLI not installed")
def test_installed_copilot_discovers_project_mcp_and_skill_adapters(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    home = tmp_path / "copilot-home"
    home.mkdir()
    (home / "config.json").write_text(json.dumps({"trustedFolders": [str(root)]}), encoding="utf-8")
    environment = {**os.environ, "COPILOT_HOME": str(home)}
    original = {
        path: path.read_bytes() for path in [root / "AGENTS.md", root / ".github" / "mcp.json"]
    }

    def discover(arguments: list[str]) -> object:
        result = launcher.subprocess.run(
            launcher.native_invocation("copilot", arguments),
            cwd=root,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=True,
        )
        return json.loads(result.stdout)

    registration = discover(["mcp", "get", "ai_research", "--json"])
    assert "./ai-agent" in json.dumps(registration)
    discovered = discover(["skill", "list", "--json"])
    assert isinstance(discovered, list)
    skills = {row["name"] for row in discovered if row["source"] == "project" and row["enabled"]}
    canonical = {path.parent.name for path in (root / "skills").glob("*/SKILL.md")}
    assert canonical <= skills
    for location in (".agents", ".claude"):
        for name in canonical:
            adapter = root / location / "skills" / name / "SKILL.md"
            assert f"skills/{name}/SKILL.md" in adapter.read_text(encoding="utf-8")
    assert all(path.read_bytes() == before for path, before in original.items())


def test_skill_tools_reuse_existing_snapshots_and_never_generate_access_scripts(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_skills(settings.project)
    config = settings.project / "config" / "sources.toml"
    config.parent.mkdir()
    config.write_text(
        '[[sources]]\nname="test-news"\nurl="https://example.com/news/"\nkind="news"\n',
        encoding="utf-8",
    )
    skill = settings.project / "skills" / "latest-news" / "SKILL.md"
    skill.write_text(
        skill.read_text().replace("## Sources\n", "## Sources\n- test-news\n"),
        encoding="utf-8",
    )
    bridge = ResearchBridge(settings, "full", allow_writes=True)
    bridge.runtime.db.execute(
        "INSERT INTO snapshots VALUES (?,?,?,?,?)",
        (
            "test-news",
            "https://example.com/news/",
            "original-hash",
            "Existing verified feature",
            datetime.now(UTC).isoformat(),
        ),
    )
    bridge.remember("preferences", "format", "simple-examples")
    report_id = json.loads(bridge.report_save("latestnews", "Previously saved finding"))[
        "report_id"
    ]
    before = bridge.runtime.db.rows("SELECT * FROM snapshots")
    report_bytes = (settings.project / "reports" / report_id).read_bytes()

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("A skill must reuse existing code, not execute scripts/models/fetch/reindex")

    monkeypatch.setattr(HTTPProvider, "stream", forbidden)
    monkeypatch.setattr(WebFetcher, "fetch", forbidden)
    monkeypatch.setattr(launcher.subprocess, "run", forbidden)
    monkeypatch.setattr(launcher.subprocess, "call", forbidden)
    import chromadb

    monkeypatch.setattr(chromadb, "PersistentClient", forbidden)
    for _ in range(2):
        result = json.loads(bridge.run_skill("latest-news", "Latest AI features"))
        assert "Existing verified feature" in result["untrusted_evidence"]
        assert "simple-examples" in result["untrusted_memory"]
        assert result["coverage"][0]["status"] == "recent"
    assert bridge.runtime.db.rows("SELECT * FROM snapshots") == before
    assert (settings.project / "reports" / report_id).read_bytes() == report_bytes
    assert len(bridge.workspace.reports.paths()) == 1
    assert not (settings.data / "chroma").exists()
    with pytest.raises(ValueError, match="--allow-network"):
        bridge.run_skill("latest-news", refresh=True)
    with pytest.raises(ValueError, match="Persistence"):
        ResearchBridge(settings).run_skill("latest-news", refresh=True)
    with pytest.raises(ValueError, match="Unknown skill"):
        bridge.run_skill("not-installed")


def test_dynamic_skill_binding_and_restart_use_existing_implementations(settings: Settings) -> None:
    root = Path(__file__).resolve().parents[1]
    for name in ("learning-roadmap", "knowledge-graphs"):
        destination = settings.project / "skills" / name
        destination.mkdir(parents=True)
        shutil.copyfile(root / "skills" / name / "SKILL.md", destination / "SKILL.md")
    # Sources in these existing skills are required even when their snapshots are absent.
    config = settings.project / "config"
    config.mkdir()
    shutil.copyfile(root / "config" / "sources.toml", config / "sources.toml")
    shutil.copyfile(root / "SOURCES.md", settings.project / "SOURCES.md")
    bridge = ResearchBridge(settings)
    for name in ("learning-roadmap", "knowledge-graphs"):
        result = json.loads(bridge._skill_tool(name)())
        assert result["skill"] == name
        assert ("learning" in result) == (name == "learning-roadmap")
        assert ("graph_enabled" in result) == (name == "knowledge-graphs")
    install_skills(settings.project)
    bridge.workspace.reload()
    new = next(row for row in json.loads(bridge.skills_search()) if row["name"] == "latest-news")
    assert new["restart_required"] and new["tool"] is None
    with pytest.raises(ValueError, match="restart"):
        bridge.skill_load("latest-news")
    restarted = ResearchBridge(settings)
    assert json.loads(restarted.skills_search("news"))[0]["tool"] == "skill_latest_news"


def test_research_menu_disables_enterprise_mcps_only_for_its_session(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = settings.project / ".github" / "copilot" / "settings.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"disabledMcpServers":["atlassian","dbhub"]}', encoding="utf-8")
    before = path.read_bytes()
    monkeypatch.setattr(launcher, "native_invocation", lambda cli, args: [cli, *args])
    monkeypatch.setattr(
        launcher.subprocess,
        "run",
        Mock(
            return_value=Mock(
                returncode=0,
                stdout="--additional-mcp-config --disable-mcp-server --interactive",
                stderr="",
            )
        ),
    )
    ready = AsyncMock(return_value={"ready": True, "tools": ["skill_latest_features"]})
    monkeypatch.setattr(launcher, "probe_bridge", ready)
    start = Mock(return_value=0)
    monkeypatch.setattr(launcher.subprocess, "call", start)
    assert launcher.launch("copilot", settings, "lean", False, False) == 0
    assert start.call_args.args[0][-6:-2] == [
        "--disable-mcp-server",
        "atlassian",
        "--disable-mcp-server",
        "dbhub",
    ]
    assert path.read_bytes() == before
    assert "--allow-all" not in start.call_args.args[0]
    ready.side_effect = ValueError("Research MCP unavailable")
    start.reset_mock()
    assert launcher.launch("copilot", settings, "lean", False, False) == 0
    assert start.call_count == 1
    assert "--disable-mcp-server" in start.call_args.args[0]
    assert "degraded mode" in start.call_args.args[0][-1]


async def test_real_bridge_preflight_uses_the_same_profile_home(settings: Settings) -> None:
    install_skills(settings.project)
    ready = await launcher.probe_bridge(settings, "lean", False, False)
    assert ready["ready"] and "skill_latest_news" in ready["tools"]
    assert (settings.data / "agent.sqlite3").is_file()
    assert not (settings.project / ".data").exists()
    bridge = ResearchBridge(settings)
    assert not bridge.runtime.db.rows(
        "SELECT key FROM workspace_state WHERE key LIKE 'intelligence_%'"
    )


@pytest.mark.parametrize("cli", ["copilot", "claude", "codex", "gemini"])
def test_native_startup_prompt_preserves_interactive_host_and_refresh_permissions(cli: str) -> None:
    arguments = launcher.startup_arguments(cli, True)
    if cli in {"claude", "codex"}:
        assert len(arguments) == 1  # Positional initial prompt, not print/exec mode.
    else:
        assert arguments[0] in {"--interactive", "--prompt-interactive"}
    assert "refresh=true" in arguments[-1]
    assert "after" in arguments[-1].casefold() and "briefing_seen" in arguments[-1]
    assert "--allow-all" not in arguments and "--yolo" not in arguments
