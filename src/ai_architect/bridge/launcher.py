from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ai_architect.bridge.server import ResearchBridge, ToolProfile
from ai_architect.config.settings import Settings
from ai_architect.tools.safety import refuse_secrets
from ai_architect.workspace.files import read_local

CLIS = ("copilot", "claude", "codex", "gemini")
NAME = "ai_research"


def server_entry(
    settings: Settings, profile: ToolProfile, writes: bool, network: bool
) -> dict[str, Any]:
    if (writes or network) and profile != "full":
        raise ValueError("Write/network capabilities require --tool-profile full")
    if network and not writes:
        raise ValueError("Public refresh persists snapshots and requires --allow-writes")
    args = [
        "-m",
        "ai_architect.bridge",
        "serve",
        "--workspace",
        str(settings.project),
        "--data-profile",
        settings.profile_name,
        "--tool-profile",
        profile,
    ]
    if writes:
        args.append("--allow-writes")
    if network:
        args.append("--allow-network")
    return {
        "command": sys.executable,
        "args": args,
        "cwd": str(settings.project),
        "env": {
            "PYTHONPATH": str(settings.project / "src"),
            "AI_AGENT_HOME": str(settings.home),
            "AI_AGENT_CONFIG": str(settings.config_path.resolve()),
        },
    }


def write_config(path: Path, data: dict[str, Any]) -> None:
    before = path.read_bytes() if path.exists() else None
    content = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()
    if before == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(content)
    try:
        if (path.read_bytes() if path.exists() else None) != before:
            raise ValueError("Configuration changed concurrently; retry instead of overwriting")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def configure(
    cli: str, settings: Settings, profile: ToolProfile, writes: bool, network: bool
) -> list[str]:
    entry = server_entry(settings, profile, writes, network)
    if cli == "codex":
        options = {
            "command": entry["command"],
            "args": entry["args"],
            "cwd": entry["cwd"],
            **{f"env.{key}": value for key, value in entry["env"].items()},
        }
        return [
            item
            for key, value in options.items()
            for item in (
                "--config",
                f"mcp_servers.{NAME}.{key}={json.dumps(value, ensure_ascii=False)}",
            )
        ]
    if cli == "gemini":
        path = settings.project / ".gemini" / "settings.json"
        data = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
        if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
            raise ValueError("Existing Gemini configuration must contain an object of MCP servers")
        servers = data.setdefault("mcpServers", {})
        existing = servers.get(NAME)
        if (
            existing
            and existing != entry
            and (
                not isinstance(existing, dict)
                or not isinstance(existing.get("args"), list)
                or existing["args"][:3] != ["-m", "ai_architect.bridge", "serve"]
            )
        ):
            raise ValueError("Gemini ai_research server name is already owned; refusing overwrite")
        servers[NAME] = entry
        write_config(path, data)
        return []
    if cli not in ("copilot", "claude"):
        raise ValueError("Choose copilot, claude, codex or gemini")
    data = {"mcpServers": {NAME: {"type": "local" if cli == "copilot" else "stdio", **entry}}}
    if cli == "copilot":
        data["mcpServers"][NAME]["disableToolCache"] = True
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]
    path = settings.home / "bridge" / f"{cli}-{digest}.json"
    write_config(path, data)
    if cli == "copilot":
        return ["--additional-mcp-config", "@" + str(path)]
    return ["--mcp-config", str(path), "--strict-mcp-config"]


def native_invocation(cli: str, arguments: list[str]) -> list[str]:
    executable = shutil.which(cli)
    if not executable:
        raise ValueError(f"{cli} is not installed/on PATH. Install and log in separately.")
    if os.name == "nt":
        bash = os.environ.get("AI_RESEARCH_BASH") or shutil.which("bash")
        if not bash:
            raise ValueError("Launch the bridge through Git Bash: bash ./ai-agent bridge")
        # Quote arguments for Bash rather than executing npm .cmd shims through cmd.exe.
        return [bash, "--noprofile", "--norc", "-c", "exec " + shlex.join([cli, *arguments])]
    return [executable, *arguments]


def copilot_restrictions(settings: Settings) -> list[str]:
    path = settings.project / ".github" / "copilot" / "settings.json"
    if not path.exists():
        return []
    data = json.loads(read_local(path, settings.project))
    names = data.get("disabledMcpServers", []) if isinstance(data, dict) else None
    if not isinstance(names, list) or not all(isinstance(name, str) and name for name in names):
        raise ValueError("Repository disabledMcpServers must be a list of nonempty names")
    if NAME.casefold() in {name.casefold() for name in names}:
        raise ValueError("Repository policy disables ai_research; fix that policy before launching")
    return [item for name in names for item in ("--disable-mcp-server", name)]


async def probe_bridge(
    settings: Settings, profile: ToolProfile, writes: bool, network: bool
) -> dict[str, Any]:
    """Verify the real stdio server and shared context without a model or shell fallback."""
    entry = server_entry(settings, profile, writes, network)
    params = StdioServerParameters(**entry)
    async with (
        asyncio.timeout(30),
        stdio_client(params) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = await session.list_tools()
        result = await session.call_tool("workspace_context", {})
        if result.isError:
            raise ValueError("Research MCP workspace_context failed")
        return {"ready": True, "tools": [tool.name for tool in tools.tools]}


def startup_arguments(cli: str, refresh: bool, bridge_ready: bool = True) -> list[str]:
    if bridge_ready:
        prompt = (
            "Start this AI Intelligence Workspace now; do not wait for a question. "
            "Call workspace_context once, then startup_briefing with "
            f"session_id='{uuid4().hex}' and refresh={str(refresh).lower()}. "
        )
    else:
        prompt = (
            "Start this AI Intelligence Workspace in degraded mode; do not wait for a "
            "question. The ai_research MCP is unavailable, so do not call it. Read "
            "AGENTS.md, MEMORY.md, KNOWLEDGE.md, SOURCES.md, relevant skills and recent reports. "
        )
    prompt += (
        "Present a useful AI INTELLIGENCE BRIEF following its sections and evidence rules. "
        "Include what changed, what matters, industry/framework/MCP/model updates, patterns, "
        "personalized next learning with why/effort, and recommended commands. "
        "Distinguish cached baselines from verified new releases. If fresh evidence is absent, "
        "explain recent known state, durable trends and one concrete next learning action. "
        "After displaying a tool-backed brief, call briefing_seen with its brief_id only. "
        "Do not generate SQL/scripts, rebuild indexes, create reports or rewrite workspace files. "
        "A tool failure is a fallback event, not a reason to stop."
    )
    if cli == "copilot":
        return ["--interactive", prompt]
    if cli == "gemini":
        return ["--prompt-interactive", prompt]
    return [prompt]


def launch(cli: str, settings: Settings, profile: ToolProfile, writes: bool, network: bool) -> int:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(settings.project / "src")
    environment["MSYS2_ARG_CONV_EXCL"] = "*"
    help_result = subprocess.run(
        native_invocation(cli, ["--help"]),
        cwd=settings.project,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    expected = {
        "copilot": "--additional-mcp-config",
        "claude": "--mcp-config",
        "codex": "--config",
        "gemini": "--help",
    }[cli]
    help_text = help_result.stdout + help_result.stderr
    if help_result.returncode or expected not in help_text:
        raise ValueError(f"{cli} does not advertise required bridge options; update/check its help")
    if cli == "claude" and "--strict-mcp-config" not in help_text:
        raise ValueError("Claude version lacks --strict-mcp-config; update before bridging")
    required_prompt = {
        "copilot": "--interactive",
        "claude": "[prompt]",
        "codex": "[PROMPT]",
        "gemini": "--prompt-interactive",
    }[cli]
    if required_prompt.casefold() not in help_text.casefold():
        raise ValueError(
            f"{cli} does not advertise an interactive startup prompt; update/check help"
        )
    restrictions = copilot_restrictions(settings) if cli == "copilot" else []
    if restrictions and "--disable-mcp-server" not in help_text:
        raise ValueError("Copilot version lacks --disable-mcp-server; update before launching")
    bridge_ready = True
    bridge_error = ""
    try:
        ready = asyncio.run(probe_bridge(settings, profile, writes, network))
        arguments = configure(cli, settings, profile, writes, network)
    except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
        bridge_ready = False
        bridge_error = str(exc)
        arguments = []
        if cli == "copilot" and "--disable-mcp-server" in help_text:
            arguments += ["--disable-mcp-server", NAME]
    arguments += restrictions
    arguments += startup_arguments(cli, network, bridge_ready)
    if bridge_ready:
        print(f"Research MCP ready; {len(ready['tools'])} existing tools available.")
    else:
        print(
            "Research MCP unavailable; launching the native host with local degraded-mode "
            f"instructions. {bridge_error}"
        )
    print(
        f"Starting {cli} in {settings.project}; "
        f"tools={profile}, writes={writes}, refresh={network}."
    )
    print("Native CLI permissions/login remain in control. No secondary model is used.")
    print("The host model will present the startup brief; its normal usage charges may apply.")
    return subprocess.call(native_invocation(cli, arguments), cwd=settings.project, env=environment)


def menu() -> list[str]:
    print("AI Research Workspace - choose your provider")
    for number, cli in enumerate(CLIS[:3], 1):
        print(f"  {number}) {cli} ({'installed' if shutil.which(cli) else 'not on PATH'})")
    print("  4) groq (API; requires GROQ_API_KEY)")
    print(f"  5) gemini ({'installed' if shutil.which('gemini') else 'not on PATH'})")
    print("  6) Standalone Python agent (configured default/local model)")
    selected = input("Choose [1]: ").strip() or "1"
    if selected not in {"1", "2", "3", "4", "5", "6"}:
        raise ValueError("Choose a number between 1 and 6")
    if selected == "4":
        return ["groq"]
    if selected == "6":
        return ["standalone"]
    print(
        "Access: 1) cached/read-only  2) save memory/reports/progress  "
        "3) also refresh public sources"
    )
    access = input("Choose access [1]: ").strip() or "1"
    if access not in {"1", "2", "3"}:
        raise ValueError("Choose access 1, 2 or 3")
    cli = "gemini" if selected == "5" else CLIS[int(selected) - 1]
    args = ["launch", "--cli", cli]
    if access != "1":
        args += ["--tool-profile", "full", "--allow-writes"]
    if access == "3":
        args.append("--allow-network")
    return args


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the research workspace inside a native AI CLI"
    )
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor")
    sub.add_parser("standalone")
    groq = sub.add_parser("groq", help="Use the Groq API with the existing workspace CLI")
    groq.add_argument("--workspace", type=Path, default=Path.cwd())
    groq.add_argument("--data-profile", default="groq")
    for name in ("serve", "launch", "install", "test"):
        command = sub.add_parser(name)
        command.add_argument("--workspace", type=Path, default=Path.cwd())
        command.add_argument("--data-profile", default="local")
        command.add_argument("--tool-profile", choices=("lean", "read", "full"), default="lean")
        command.add_argument("--allow-writes", action="store_true")
        command.add_argument("--allow-network", action="store_true")
        if name in {"launch", "install"}:
            command.add_argument("--cli", choices=CLIS, required=True)
    try:
        arguments = list(sys.argv[1:] if argv is None else argv)
        args = parser.parse_args(arguments or menu())
        if args.action == "doctor":
            print(json.dumps({cli: bool(shutil.which(cli)) for cli in CLIS}, indent=2))
            return 0
        if args.action == "standalone":
            return subprocess.call([sys.executable, "-m", "ai_architect"])
        settings = Settings(args.workspace, profile=args.data_profile)
        if args.action == "test":
            print(
                json.dumps(
                    asyncio.run(
                        probe_bridge(
                            settings, args.tool_profile, args.allow_writes, args.allow_network
                        )
                    ),
                    indent=2,
                )
            )
            return 0
        if args.action == "groq":
            if settings.profile.provider != "groq":
                raise ValueError("The selected profile must use provider='groq'")
            settings.key()
            print(f"Starting Groq API model {settings.profile.model}; workspace={settings.project}")
            print("Uses GROQ_API_KEY, not a CLI subscription. Type / for commands and skills.")
            environment = os.environ.copy()
            environment["PYTHONPATH"] = str(settings.project / "src")
            return subprocess.call(
                [
                    sys.executable,
                    "-m",
                    "ai_architect",
                    "--project",
                    str(settings.project),
                    "--profile",
                    settings.profile_name,
                ],
                cwd=settings.project,
                env=environment,
            )
        if args.action == "serve":
            ResearchBridge(
                settings, args.tool_profile, args.allow_writes, args.allow_network
            ).server.run(transport="stdio")
            return 0
        if args.action == "install":
            options = configure(
                args.cli, settings, args.tool_profile, args.allow_writes, args.allow_network
            )
            print(json.dumps({"cli": args.cli, "session_arguments": options}, indent=2))
            return 0
        return launch(args.cli, settings, args.tool_profile, args.allow_writes, args.allow_network)
    except (KeyboardInterrupt, EOFError):
        print("Cancelled.", file=sys.stderr)
        return 130
    except Exception as exc:
        text = str(exc) if isinstance(exc, ValueError) else f"Bridge failed ({type(exc).__name__})"
        try:
            refuse_secrets(text)
        except ValueError:
            text = "Bridge failed; error detail withheld to protect credentials"
        print(text, file=sys.stderr)
        return 1
