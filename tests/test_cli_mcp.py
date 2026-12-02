import io
import sys
from pathlib import Path

import pytest
from rich.console import Console

from ai_architect.cli.app import Application, display_error, interactive, main
from ai_architect.config.settings import Settings
from ai_architect.mcp.client import MCPClient, Server
from ai_architect.storage.database import Database
from ai_architect.tools.metrics import Metrics


async def test_offline_cli_commands_and_explicit_session_save(settings: Settings) -> None:
    output = io.StringIO()
    app = Application(settings, Console(file=output, width=120))
    for command in [
        "/status",
        "/help",
        "/models",
        "/memory show",
        "/context show",
        "/sources",
        "/learn roadmap",
        "/learn next",
        "/learn complete llms",
        "/remember projects demo local-first",
        "/memory",
        "/session save",
        "/session list",
        "/news",
        "/changes",
        "/weekly-report",
        "/trends",
        "/mcp list",
        "/mcp register",
        "/metrics",
        "/costs",
        "/cache clear",
        "/doctor",
    ]:
        assert await app.dispatch(command)
    assert "local-first" in output.getvalue()
    assert "No recorded changes" in output.getvalue()
    assert len(app.runtime.db.rows("SELECT * FROM sessions")) == 1
    assert await app.dispatch("/exit") is False
    with pytest.raises(ValueError, match="Unknown command"):
        await app.dispatch("/nonexistent")
    await app.dispatch("/forget projects demo")
    assert app.runtime.memory.show() == []


async def test_context_file_boundaries(settings: Settings, tmp_path: Path) -> None:
    app = Application(settings, Console(file=io.StringIO()))
    (tmp_path / "example.txt").write_text("safe sample", encoding="utf-8")
    await app.dispatch("/context add example.txt")
    assert "safe sample" in app.runtime.session.messages[0].content
    with pytest.raises(ValueError, match="inside"):
        await app.dispatch("/context add ..\\outside.txt")
    (tmp_path / "credential.txt").write_text("password=not-real", encoding="utf-8")
    with pytest.raises(ValueError, match="credential"):
        await app.dispatch("/context add credential.txt")


async def test_mcp_requires_approval_and_valid_registration(settings: Settings) -> None:
    app = Application(settings, Console(file=io.StringIO()))
    assert not MCPClient(settings.config_dir / "missing.toml", app.runtime.metrics).servers
    with pytest.raises(ValueError, match="Unknown"):
        await app.dispatch("/mcp test nonexistent")
    with pytest.raises(ValueError):
        Server(transport="http", url="http://example.com")
    with pytest.raises(ValueError):
        Server(transport="stdio")


async def test_real_local_mcp_handshake_and_tool_call(db: Database, tmp_path: Path) -> None:
    # A local, deterministic server without file/network access; no third-party service.
    code = (
        "from mcp.server.fastmcp import FastMCP\n"
        "m=FastMCP('test')\n"
        "@m.tool()\n"
        "def add(a: int, b: int) -> int:\n"
        "    return a+b\n"
        "m.run(transport='stdio')\n"
    )
    client = MCPClient(tmp_path / "missing.toml", Metrics(db))
    client.servers["test"] = Server(command=sys.executable, args=["-c", code])
    tools = await client.probe("test")
    assert tools[0]["name"] == "add"
    result = await client.call("test", "add", {"a": 2, "b": 3})
    assert result["content"][0]["text"] == "5"
    metrics = Metrics(db).summary()
    assert sum(row["tool_calls"] for row in metrics) == 2
    assert sum(row["successes"] for row in metrics) == 2


def test_unexpected_error_does_not_echo_details() -> None:
    output = io.StringIO()
    display_error(Console(file=output), RuntimeError("confidential text"))
    assert "confidential" not in output.getvalue()
    assert "RuntimeError" in output.getvalue()


async def test_interactive_requires_terminal_without_constructing_console_ui(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("A headless launch must not construct a Windows console UI")

    monkeypatch.setattr("ai_architect.cli.app.PromptSession", forbidden)
    app = Application(settings, Console(file=io.StringIO()))
    with pytest.raises(ValueError, match="requires a terminal"):
        await interactive(app)


@pytest.mark.parametrize("line", ["C:/Program Files/Git/workspace show", "Explain RAG"])
def test_command_mode_rejects_chat_or_converted_paths_before_startup(
    line: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Invalid command must not initialize the application or contact a model")

    monkeypatch.setattr(Application, "__init__", forbidden)
    monkeypatch.setattr(sys, "argv", ["ai-agent", "command", line])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert "command requires a slash command" in capsys.readouterr().err
