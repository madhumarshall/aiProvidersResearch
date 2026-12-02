import json
import os
import shlex
import shutil
import sys
import tomllib
from pathlib import Path
from unittest.mock import Mock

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
        loaded = await session.call_tool("skill_load", {"name": "latest-news"})
        assert not loaded.isError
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
        Mock(return_value=Mock(returncode=0, stdout="--additional-mcp-config", stderr="")),
    )
    start = Mock(return_value=0)
    monkeypatch.setattr(launcher.subprocess, "call", start)
    assert launcher.launch("copilot", settings, "lean", False, False) == 0
    arguments = start.call_args.args[0]
    assert arguments[:2] == ["copilot", "--additional-mcp-config"]
    assert "--allow-all" not in arguments
    assert start.call_args.kwargs["cwd"] == settings.project
    assert start.call_args.kwargs["env"]["MSYS2_ARG_CONV_EXCL"] == "*"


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
