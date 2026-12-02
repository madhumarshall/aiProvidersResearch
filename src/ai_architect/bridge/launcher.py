from __future__ import annotations

import argparse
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

from ai_architect.bridge.server import ResearchBridge, ToolProfile
from ai_architect.config.settings import Settings
from ai_architect.tools.safety import refuse_secrets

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
        "env": {"PYTHONPATH": str(settings.project / "src")},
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
            "env.PYTHONPATH": entry["env"]["PYTHONPATH"],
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
    arguments = configure(cli, settings, profile, writes, network)
    print(
        f"Starting {cli} in {settings.project}; "
        f"tools={profile}, writes={writes}, refresh={network}."
    )
    print("Native CLI permissions/login remain in control. No secondary model is used.")
    return subprocess.call(native_invocation(cli, arguments), cwd=settings.project, env=environment)


def menu() -> list[str]:
    print("AI Research Workspace - choose your host CLI (uses its existing model/login)")
    for number, cli in enumerate(CLIS, 1):
        print(f"  {number}) {cli} ({'installed' if shutil.which(cli) else 'not on PATH'})")
    print("  5) Standalone Python agent")
    selected = input("Choose [1]: ").strip() or "1"
    if selected not in {"1", "2", "3", "4", "5"}:
        raise ValueError("Choose a number between 1 and 5")
    if selected == "5":
        return ["standalone"]
    print(
        "Access: 1) cached/read-only  2) save memory/reports/progress  "
        "3) also refresh public sources"
    )
    access = input("Choose access [1]: ").strip() or "1"
    if access not in {"1", "2", "3"}:
        raise ValueError("Choose access 1, 2 or 3")
    args = ["launch", "--cli", CLIS[int(selected) - 1]]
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
    for name in ("serve", "launch", "install"):
        command = sub.add_parser(name)
        command.add_argument("--workspace", type=Path, default=Path.cwd())
        command.add_argument("--data-profile", default="local")
        command.add_argument("--tool-profile", choices=("lean", "read", "full"), default="lean")
        command.add_argument("--allow-writes", action="store_true")
        command.add_argument("--allow-network", action="store_true")
        if name != "serve":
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
