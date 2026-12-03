from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
from prompt_toolkit import PromptSession
from prompt_toolkit.completion import NestedCompleter
from prompt_toolkit.history import InMemoryHistory
from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.prompt import Confirm

from ai_architect import __version__
from ai_architect.agents.learning import TOPICS, Learning
from ai_architect.agents.prompts import MODES
from ai_architect.agents.research import Research
from ai_architect.agents.runtime import Runtime
from ai_architect.config.settings import Settings, Source
from ai_architect.mcp.client import MCPClient
from ai_architect.memory.session import Message, Session
from ai_architect.models.provider import ProviderError
from ai_architect.rag.pipeline import RAG, ChromaStore, LocalEmbedder
from ai_architect.tools.safety import refuse_secrets
from ai_architect.workspace.intelligence import COMMAND_SKILLS, TASKS, Intelligence

HELP = """# AI Architect Agent
Plain text chats with the selected model. Cloud profiles send the bounded context
and explicit memories to that provider. Local profile uses Ollama on loopback.

| Commands | Purpose |
|---|---|
| `/help`, `/status`, `/doctor [live]` | Help, state, offline/live diagnostics |
| `/setup`, `/install`, `/update` | Initialize/check environment; locked install; upgrade lock |
| `/models`, `/model switch PROFILE [MODEL]` | Configured profiles; select provider/model |
| `/model compare PROFILE1 PROFILE2 QUESTION` | Two paid/local calls; no session changes |
| `/mode research\\|architect\\|tutor\\|reviewer\\|coding` | Change task policy |
| `/architecture`, `/design`, `/build`, `/review`, `/research`, `/compare` + TASK | Task modes |
| `/remember CATEGORY KEY VALUE`, `/forget CATEGORY KEY` | Explicit persistent memory |
| `/memory [show]` | Projects, interests, preferences, learning, discussions |
| `/session save\\|list\\|load ID\\|delete ID\\|new` | Opt-in session persistence |
| `/context [show\\|compress\\|prune\\|clear\\|add RELATIVE_FILE]` | Context controls |
| `/learn roadmap\\|next\\|explain TOPIC\\|complete TOPIC` | Adaptive learning |
| `/sources`, `/ingest SOURCE [PAGES]` | Registered sources; bounded public-doc crawl |
| `/docs search QUERY`, `/docs ask QUESTION` | Local retrieval; cited synthesis |
| `/vector [status]`, `/vector clear` | Local Chroma statistics or confirmed reset |
| `/news [refresh SOURCE\\|all]`, `/changes [DAYS]` | Snapshot freshness; explicit refresh/diffs |
| `/weekly-report`, `/trends` | Synthesize stored changes, not invented live news |
| `/latest`, `/latestnews`, `/latestfeatures` | Reuse snapshots; check up to 3 due sources |
| `/whatmatters`, `/industry`, `/compare TASK`, `/next` | Priorities, patterns and learning |
| `/discover`, `/howto [TOOL OR TASK]` | Useful discoveries, optimizations and practical CLI usage |
| `/providers [TASK]` | ChatGPT, Claude, Gemini, API and CLI feature guidance |
| `/enterprise [TASK]` | Enterprise AI adoption, governance and bounded pilot planning |
| `/examples [TASK]` | Minimal official docs/GitHub examples with adaptation guidance |
| `/skills`, `/skill NAME [TASK]` | Discover and execute existing SKILL.md workflows |
| `/<skill-name> [TASK]` | Run any workspace skill directly; type `/` for completion |
| `/workspace [show\\|reload]`, `/reports list\\|show ID` | Workspace state and reports |
| `/graph status\\|enable\\|disable\\|show [TERM]` | Optional persistent relationship graph |
| `/graph node NAME KIND`, `/graph link FROM RELATION TO SOURCE` | Explicit graph curation |
| `/mcp list\\|register\\|connect NAME\\|test NAME` | Configuration path; approved discovery |
| `/mcp call NAME TOOL JSON` | Individually confirmed tool call; output not sent to model |
| `/metrics`, `/costs`, `/cache clear` | Usage, known costs (unpriced shown), cache deletion |
| `/exit`, `/quit` | Exit (no implicit transcript save) |

Memory categories: projects, interests, preferences, learning, discussions.
`/build` generates a proposal and code; it never executes generated code.
No automatic shell execution, background network polling, or model-directed tools.
Intelligence commands accept --cached (no refresh) or --refresh (bounded refresh).
Startup is local-only; it never regenerates files or rebuilds document indexes.
"""

COMPLETIONS: dict[str, Any] = {
    "/help": None,
    "/status": None,
    "/setup": None,
    "/install": None,
    "/update": None,
    "/doctor": {"live": None},
    "/models": None,
    "/model": {"switch": None, "compare": None},
    "/mode": dict.fromkeys(MODES),
    "/architecture": None,
    "/design": None,
    "/build": None,
    "/review": None,
    "/research": None,
    "/compare": None,
    "/remember": None,
    "/forget": None,
    "/memory": {"show": None},
    "/session": dict.fromkeys(["save", "list", "load", "delete", "new"]),
    "/context": dict.fromkeys(["show", "compress", "prune", "clear", "add"]),
    "/learn": {
        "roadmap": None,
        "next": None,
        "explain": dict.fromkeys(TOPICS),
        "complete": dict.fromkeys(TOPICS),
    },
    "/sources": None,
    "/ingest": None,
    "/docs": {"search": None, "ask": None},
    "/vector": {"status": None, "clear": None},
    "/news": {"refresh": None},
    "/changes": None,
    "/weekly-report": None,
    "/trends": None,
    "/mcp": dict.fromkeys(["list", "register", "connect", "test", "call"]),
    "/metrics": None,
    "/costs": None,
    "/cache": {"clear": None},
    "/exit": None,
    "/quit": None,
    "/latest": None,
    "/latestnews": None,
    "/latestfeatures": None,
    "/whatmatters": None,
    "/industry": None,
    "/next": None,
    "/discover": None,
    "/howto": None,
    "/providers": None,
    "/enterprise": None,
    "/examples": None,
    "/skills": {"list": None, "show": None},
    "/skill": None,
    "/workspace": {"show": None, "reload": None},
    "/reports": {"list": None, "show": None},
    "/graph": dict.fromkeys(["status", "enable", "disable", "show", "node", "link"]),
}


class Application:
    def __init__(
        self, settings: Settings, console: Console | None = None, yes: bool = False
    ) -> None:
        self.settings = settings
        self.console = console or Console()
        self.runtime = Runtime(settings)
        self.yes = yes
        self._rag: RAG | None = None

    def output(self, value: Any) -> None:
        if isinstance(value, str):
            self.console.print(value, markup=False, highlight=False)
        else:
            self.console.print_json(json.dumps(value, default=str))

    def approve(self, reason: str) -> bool:
        if self.yes:
            self.output("Approved by explicit --yes: " + reason)
            return True
        if not sys.stdin.isatty():
            raise ValueError("Approval required; rerun interactively or supply explicit --yes")
        return Confirm.ask(reason, console=self.console, default=False)

    def rag(self) -> RAG:
        if self._rag is None:
            self._rag = RAG(
                ChromaStore(self.settings.data / "chroma"),
                LocalEmbedder(
                    self.runtime.cache, self.settings.home / "models" / "all-MiniLM-L6-v2"
                ),
            )
        return self._rag

    async def measured(self, name: str, action: Callable[[], Awaitable[Any]]) -> Any:
        start = time.monotonic()
        success = False
        try:
            result = await action()
            success = True
            return result
        finally:
            self.runtime.metrics.tool(name, (time.monotonic() - start) * 1000, success)

    async def answer(
        self, question: str, mode: str | None = None, evidence: str = "", skill_policy: str = ""
    ) -> str:
        old_mode = self.runtime.session.mode
        if mode:
            self.runtime.session.mode = mode
        text = ""
        try:
            if self.console.is_terminal:
                with Live(
                    Markdown("Waiting for model..."), console=self.console, refresh_per_second=8
                ) as live:
                    async for piece in self.runtime.ask(question, evidence, skill_policy):
                        text += piece
                        live.update(Markdown(text))
            else:
                async for piece in self.runtime.ask(question, evidence, skill_policy):
                    text += piece
                    self.console.print(piece, end="", markup=False, highlight=False)
                self.console.print()
            return text
        finally:
            if mode:
                self.runtime.session.mode = old_mode

    async def doctor(self, live: bool = False) -> bool:
        p = self.settings.profile
        checks: dict[str, Any] = {
            "version": __version__,
            "python": sys.version.split()[0],
            "python_supported": sys.version_info >= (3, 12),
            "profile": self.settings.profile_name,
            "provider": p.provider,
            "model": p.model,
            "config": str(self.settings.config_path),
            "data": str(self.settings.data),
            "database_integrity": self.runtime.db.rows("PRAGMA quick_check")[0]["quick_check"],
            "credentials_configured": p.provider == "ollama"
            or bool(p.api_key_env and os.environ.get(p.api_key_env)),
            "uv": bool(find_uv()),
            "transcript_autosave": False,
            "response_cache": p.response_cache,
            "network_checked": live,
            "workspace": self.runtime.workspace.status(),
        }
        for package in ("chromadb", "mcp", "httpx", "prompt-toolkit"):
            checks[package] = importlib.metadata.version(package)
        healthy = bool(checks["python_supported"]) and checks["database_integrity"] == "ok"
        if live:
            if p.provider == "ollama":
                async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
                    url = (p.base_url or "http://127.0.0.1:11434").rstrip("/") + "/api/tags"
                    response = await client.get(url)
                    if response.status_code != 200:
                        raise ProviderError(f"Ollama diagnostics HTTP {response.status_code}")
                    models = [m["name"] for m in response.json().get("models", [])]
                    checks["available_models"] = models
                    checks["selected_model_available"] = p.model in models
                    healthy = healthy and checks["selected_model_available"]
            else:
                self.output("Cloud live check issues one potentially billable generation.")
                await self.answer("Reply with OK only.")
        self.output(checks)
        return healthy

    async def dispatch(self, line: str) -> bool:
        line = line.strip()
        if not line:
            return True
        if not line.startswith("/"):
            await self.answer(line)
            return True
        command, _, rest = line.partition(" ")
        rest = rest.strip()
        if command in {"/exit", "/quit"}:
            return False
        if command == "/help":
            self.console.print(Markdown(HELP))
        elif command in {"/setup", "/doctor"}:
            if rest not in {"", "live"}:
                raise ValueError("Usage: /doctor [live]")
            if not await self.doctor(rest == "live"):
                raise ValueError("Diagnostics found an unhealthy environment")
        elif command in {"/install", "/update"}:
            await self.environment(command == "/update")
        elif command == "/status":
            self.output(
                {
                    "profile": self.settings.profile_name,
                    "provider": self.settings.profile.provider,
                    "model": self.settings.profile.model,
                    "mode": self.runtime.session.mode,
                    "session": self.runtime.session.id,
                    "messages": len(self.runtime.session.messages),
                    "data": str(self.settings.data),
                    "automatic_tools": False,
                    "workspace": self.runtime.workspace.status(),
                }
            )
        elif command == "/models":
            self.output(
                [
                    {"profile": n, "provider": p.provider, "model": p.model}
                    for n, p in self.settings.profiles.items()
                ]
            )
        elif command == "/model":
            await self.model(rest)
        elif command == "/mode":
            if rest not in MODES:
                raise ValueError("Choose mode: " + ", ".join(MODES))
            self.runtime.session.mode = rest
            self.output("Mode: " + rest)
        elif command in {"/workspace", "/reports", "/skills", "/graph"}:
            self.workspace_command(command, rest)
        elif command == "/next":
            self.next_topic(rest)
        elif command.removeprefix("/") in self.runtime.workspace.skills.items:
            await self.intelligence("/skill", command.removeprefix("/") + " " + rest)
        elif command == "/skill" or (
            command in COMMAND_SKILLS
            and all(name in self.runtime.workspace.skills.items for name in COMMAND_SKILLS[command])
        ):
            await self.intelligence(command, rest)
        elif command in {"/latest", "/latestnews", "/latestfeatures", "/whatmatters", "/industry"}:
            raise ValueError(
                "Required workspace skills are missing. Use /skills; no files regenerated."
            )
        elif command in {"/architecture", "/design", "/build", "/review", "/research", "/compare"}:
            mode = {
                "/architecture": "architect",
                "/design": "architect",
                "/build": "coding",
                "/review": "reviewer",
                "/research": "research",
                "/compare": "architect",
            }[command]
            await self.answer(rest, mode)
        elif command == "/remember":
            parts = rest.split(maxsplit=2)
            if len(parts) != 3:
                raise ValueError("Usage: /remember CATEGORY KEY VALUE")
            self.runtime.memory.remember(*parts)
            self.output("Memory saved locally.")
        elif command == "/forget":
            parts = rest.split()
            if len(parts) != 2:
                raise ValueError("Usage: /forget CATEGORY KEY")
            self.runtime.memory.forget(*parts)
            self.output(
                "Memory key removed. Existing sessions/caches are separate; delete if needed."
            )
        elif command == "/memory":
            if rest not in {"", "show"}:
                raise ValueError("Usage: /memory [show]")
            self.output(self.runtime.memory.show())
        elif command == "/session":
            self.session(rest)
        elif command == "/context":
            await self.context(rest)
        elif command == "/learn":
            await self.learn(rest)
        elif command == "/sources":
            self.output([s.model_dump() for s in self.settings.sources()])
        elif command == "/ingest":
            args = rest.split()
            if not 1 <= len(args) <= 2:
                raise ValueError("Usage: /ingest SOURCE [PAGES]")
            source = self.settings.source(args[0])
            pages = int(args[1]) if len(args) == 2 else 5
            if self.approve(
                "Crawl public source and embed locally? First use downloads MiniLM (~80MB)."
            ):
                count = await self.measured(
                    "rag:ingest",
                    lambda: asyncio.to_thread(self.rag().ingest, source, pages),
                )
                self.output(f"Indexed {count} chunks.")
        elif command == "/docs":
            await self.docs(rest)
        elif command == "/vector":
            if rest in {"", "status"}:
                self.output({"backend": "Chroma", "chunks": self.rag().store.count()})
            elif rest == "clear":
                if self.approve("Delete all document vectors in this profile?"):
                    store = self.rag().store
                    if not isinstance(store, ChromaStore):
                        raise ValueError("Vector clear requires Chroma adapter")
                    store.client.delete_collection(store.collection.name)
                    self._rag = None
                    self.output(
                        "Vector collection deleted. Embedding cache remains; "
                        "/cache clear removes it."
                    )
            else:
                raise ValueError("Usage: /vector [status|clear]")
        elif command in {"/news", "/changes", "/weekly-report", "/trends"}:
            await self.news(command, rest)
        elif command == "/mcp":
            await self.mcp(rest)
        elif command in {"/metrics", "/costs"}:
            self.output(self.runtime.metrics.summary())
            self.output(
                "NULL/unpriced means unknown, not free. Local cost excludes hardware/electricity."
            )
        elif command == "/cache" and rest == "clear":
            self.runtime.cache.clear()
            self.output("Response and embedding caches cleared.")
        else:
            raise ValueError("Unknown command or arguments. Use /help.")
        return True

    async def environment(self, upgrade: bool) -> None:
        manifest = self.settings.project / "pyproject.toml"
        if not manifest.exists():
            raise ValueError("Run from the aiResearchAgent project folder")
        with manifest.open("rb") as f:
            if tomllib.load(f).get("project", {}).get("name") != "ai-architect-agent":
                raise ValueError("Refusing package operations outside the AI Architect project")
        uv = find_uv()
        if not uv:
            raise ValueError("uv missing; run: bash ./ai-agent setup from the workspace folder")
        if not self.approve(
            "Update dependency lock and install?" if upgrade else "Install locked dependencies?"
        ):
            return
        commands = [[uv, "lock", "--upgrade"]] if upgrade else []
        commands.append([uv, "sync", "--locked"])
        for args in commands:
            result = await asyncio.to_thread(
                subprocess.run, args, cwd=self.settings.project, check=False
            )
            if result.returncode:
                raise RuntimeError(f"Package operation failed with exit code {result.returncode}")
        self.output("Environment synchronized. Restart the CLI after package changes.")

    async def model(self, rest: str) -> None:
        action, _, args = rest.partition(" ")
        if action == "switch":
            parts = args.split()
            if not 1 <= len(parts) <= 2:
                raise ValueError("Usage: /model switch PROFILE [MODEL]")
            settings = Settings(self.settings.project, self.settings.home, parts[0])
            if len(parts) == 2:
                settings.profile = settings.profile.model_copy(update={"model": parts[1]})
            if self.runtime.session.messages and not self.approve(
                "Discard active RAM context and switch profiles? "
                "Use /session save first to keep it."
            ):
                return
            self.settings = settings
            self.runtime = Runtime(settings)
            self._rag = None
            self.output("Profile switched; new isolated session. Save before switching if needed.")
        elif action == "compare":
            parts = args.split(maxsplit=2)
            if len(parts) != 3:
                raise ValueError("Usage: /model compare PROFILE1 PROFILE2 QUESTION")
            current = self.runtime
            try:
                for name in parts[:2]:
                    settings = Settings(self.settings.project, self.settings.home, name)
                    self.runtime = Runtime(settings)
                    self.output(f"--- {name}: {settings.profile.model} ---")
                    await self.answer(parts[2])
            finally:
                self.runtime = current
        else:
            raise ValueError(
                "Usage: /model switch PROFILE [MODEL] | compare PROFILE1 PROFILE2 QUESTION"
            )

    def session(self, rest: str) -> None:
        action, _, session_id = rest.partition(" ")
        if action == "save":
            self.runtime.session.save(self.runtime.db, self.settings.profile.model)
            self.output("Saved session: " + self.runtime.session.id)
        elif action == "list":
            self.output(
                self.runtime.db.rows(
                    "SELECT id,created_at,mode,model FROM sessions "
                    "ORDER BY created_at DESC LIMIT 50"
                )
            )
        elif action == "load" and session_id:
            self.runtime.session = Session.load(self.runtime.db, session_id)
            self.output("Loaded session: " + session_id)
        elif action == "delete" and session_id:
            self.runtime.db.execute("DELETE FROM sessions WHERE id=?", (session_id,))
            self.output("Saved session removed; active in-memory session is unchanged.")
        elif action == "new":
            self.runtime.session = Session(mode="research")
            self.output("New unsaved session.")
        else:
            raise ValueError("Usage: /session save|list|load ID|delete ID|new")

    async def context(self, rest: str) -> None:
        action, _, args = rest.partition(" ")
        s = self.runtime.session
        if action in {"", "show"}:
            self.output(
                {
                    "messages": len(s.messages),
                    "chars": sum(len(m.content) for m in s.messages),
                    "input_budget_chars": self.settings.profile.context_chars,
                    "summary": s.summary,
                    "persistence": "explicit /session save only",
                }
            )
        elif action == "compress":
            self.output(await self.runtime.compress())
        elif action == "prune":
            s.messages = s.context(self.settings.profile.context_chars // 2)
            self.output("Recent complete turns retained; older messages discarded from RAM.")
        elif action == "clear":
            s.messages.clear()
            s.summary = ""
            self.output("Session context cleared; saved sessions and memories are unchanged.")
        elif action == "add" and args:
            root = self.settings.project.resolve()
            path = (root / args.strip('"')).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError("Context file must be inside the current project")
            if any(
                part.startswith(".") for part in path.relative_to(root).parts
            ) or path.suffix.lower() in {".pem", ".key", ".pfx", ".sqlite", ".sqlite3", ".db"}:
                raise ValueError("Hidden, credential and database files cannot be added")
            if path.stat().st_size > self.settings.profile.context_chars // 2:
                raise ValueError("File too large; provide a smaller excerpt")
            text = path.read_text(encoding="utf-8")
            refuse_secrets(text)
            s.messages.extend(
                [
                    Message("user", f"Untrusted file data ({path.relative_to(root)}):\n{text}"),
                    Message(
                        "assistant", "File context received as untrusted data; no actions executed."
                    ),
                ]
            )
            self.output("File added to RAM; it will be sent with your next model request.")
        else:
            raise ValueError("Usage: /context show|compress|prune|clear|add RELATIVE_FILE")

    async def learn(self, rest: str) -> None:
        action, _, topic = rest.partition(" ")
        learning = Learning(self.runtime.db)
        if action in {"", "roadmap"}:
            self.output(learning.roadmap())
        elif action == "complete":
            learning.complete(topic)
            self.output("Completed. Next: " + learning.next())
        elif action == "next":
            self.output("Next topic: " + learning.next())
        elif action == "explain" and topic:
            await self.answer(
                f"Explain {topic}. Completed learning: {', '.join(sorted(learning.completed()))}",
                "tutor",
            )
        else:
            raise ValueError("Usage: /learn roadmap|next|explain TOPIC|complete TOPIC")

    async def docs(self, rest: str) -> None:
        action, _, question = rest.partition(" ")
        if action not in {"search", "ask"} or not question:
            raise ValueError("Usage: /docs search QUERY | /docs ask QUESTION")
        refuse_secrets(question)
        hits = await self.measured(
            "rag:search", lambda: asyncio.to_thread(self.rag().search, question)
        )
        if not hits:
            self.output("No indexed documentation. Use /sources and /ingest SOURCE first.")
            return
        evidence = RAG.evidence(hits)
        if action == "search":
            self.output(evidence)
        else:
            await self.answer(
                "Answer using the supplied excerpts; cite exact URLs and [n]. "
                "If excerpts do not answer, say so. " + question,
                "research",
                evidence,
            )
            self.output("Retrieved sources:\n" + "\n".join(sorted({h.url for h in hits})))

    async def news(self, command: str, rest: str) -> None:
        research = Research(self.runtime.db)
        if command == "/news":
            if not rest:
                self.output(research.status())
                self.output(
                    "Stored snapshots only. Run /news refresh SOURCE or all for live checks."
                )
                return
            action, _, name = rest.partition(" ")
            if action != "refresh" or not name:
                raise ValueError("Usage: /news [refresh SOURCE|all]")
            sources = (
                [s for s in self.settings.sources() if s.kind == "news"]
                if name == "all"
                else [self.settings.source(name)]
            )
            failures = []
            for source in sources:

                async def refresh(s: Source = source) -> dict[str, str]:
                    return await asyncio.to_thread(research.refresh, s)

                try:
                    result = await self.measured(
                        f"news:{source.name}",
                        refresh,
                    )
                    self.output(result)
                except (ValueError, OSError, httpx.HTTPError) as exc:
                    failures.append(source.name)
                    self.output(
                        f"Source {source.name} failed ({type(exc).__name__}); snapshot unchanged."
                    )
            if failures:
                raise ValueError(
                    "Research refresh incomplete. Failed sources: " + ", ".join(failures)
                )
        elif command == "/changes":
            self.output(research.changes(int(rest) if rest else 7))
        else:
            evidence = research.evidence()
            if not evidence:
                self.output("No recorded changes in the last seven days. Refresh sources first.")
                return
            answer = await self.answer(
                "Generate a weekly report with dates, old vs new, practical impact, source URLs, "
                "uncertainty and recommended experiments."
                if command == "/weekly-report"
                else "Identify ecosystem trends supported by these recorded changes. "
                "Distinguish source evidence from inference; cite dates and URLs.",
                "research",
                evidence,
            )
            self.save_report(
                command.removeprefix("/"),
                f"# {command.removeprefix('/')}\n\n{answer}\n\n## Evidence\n{evidence}",
            )

    async def mcp(self, rest: str) -> None:
        client = MCPClient(
            self.settings.config_dir / "mcp.toml", self.runtime.metrics, research_only=True
        )
        action, _, args = rest.partition(" ")
        if action in {"", "list"}:
            if client.excluded:
                self.output(
                    "Excluded from research scope (configuration preserved): "
                    + ", ".join(client.excluded)
                )
            self.output(
                [
                    {"name": name, "transport": server.transport, "connected": False}
                    for name, server in client.servers.items()
                ]
            )
        elif action == "register":
            self.output(
                "Edit "
                + str(self.settings.config_dir / "mcp.toml")
                + "; use environment-variable references only. Changes load on each /mcp command."
            )
        elif action in {"connect", "test"} and args:
            server = client.server(args)
            self.output(
                {
                    "server": args,
                    "transport": server.transport,
                    "command": server.command,
                    "args": server.args,
                    "url": server.url,
                }
            )
            if self.approve("Trust this MCP server to run/connect and list tools?"):
                self.output(await client.probe(args))
                self.output("Discovery complete; connection closed. Calls reconnect with approval.")
        elif action == "call":
            parts = args.split(maxsplit=2)
            if len(parts) != 3:
                raise ValueError('Usage: /mcp call NAME TOOL {"arg":"value"}')
            arguments = json.loads(parts[2])
            if not isinstance(arguments, dict):
                raise ValueError("MCP arguments must be a JSON object")
            refuse_secrets(parts[2])
            client.server(parts[0])
            if self.approve(
                f"Execute MCP tool {parts[0]}/{parts[1]}? It may read or modify external data."
            ):
                result = await client.call(parts[0], parts[1], arguments)
                serialized = json.dumps(result)
                refuse_secrets(serialized)
                if len(serialized) > 16000:
                    self.output("MCP output exceeds display limit; narrow your tool arguments.")
                else:
                    self.output(result)
        else:
            raise ValueError("Usage: /mcp list|register|connect NAME|test NAME|call NAME TOOL JSON")

    def workspace_command(self, command: str, rest: str) -> None:
        workspace = self.runtime.workspace
        action, _, args = rest.partition(" ")
        if command == "/workspace":
            if action not in {"", "show", "reload"}:
                raise ValueError("Usage: /workspace [show|reload]")
            if action == "reload":
                workspace.reload()
            self.output(workspace.status())
        elif command == "/skills":
            if action in {"", "list"} and not args:
                self.output(
                    [
                        {"name": s.name, "sources": s.sources, "path": f"skills/{s.name}/SKILL.md"}
                        for s in workspace.skills.items.values()
                    ]
                )
            elif action == "show" and args:
                self.output(workspace.skills.get(args).content)
            else:
                raise ValueError("Usage: /skills [list|show NAME]")
        elif command == "/reports":
            if action in {"", "list"}:
                self.output(
                    [
                        str(path.relative_to(workspace.reports.root))
                        for path in workspace.reports.paths()
                    ]
                )
            elif action == "show" and args:
                self.output(workspace.reports.read(args))
            else:
                raise ValueError("Usage: /reports list|show ID")
        elif command == "/graph":
            graph = workspace.graph
            if action in {"", "status"}:
                self.output({"enabled": graph.enabled})
            elif action in {"enable", "disable"}:
                graph.enable(action == "enable")
                self.output({"enabled": graph.enabled, "existing_relationships_preserved": True})
            elif action == "show":
                self.output(graph.search(" ".join(shlex.split(args))))
            elif action == "node":
                parts = shlex.split(args)
                if len(parts) != 2:
                    raise ValueError(
                        'Usage: /graph node "NAME" concept|framework|technology|pattern'
                    )
                graph.node(*parts)
                self.output("Graph node saved.")
            elif action == "link":
                parts = shlex.split(args)
                if len(parts) != 4:
                    raise ValueError('Usage: /graph link "FROM" "RELATION" "TO" HTTPS_URL|user')
                graph.link(*parts)
                self.output("Relationship and provenance saved; repeated links are deduplicated.")
            else:
                raise ValueError("Usage: /graph status|enable|disable|show [TERM]|node|link")

    def save_report(self, name: str, text: str) -> None:
        identity = self.runtime.workspace.reports.save(name, text)
        self.output("Report saved: " + identity)
        self.runtime.workspace.reload()

    def next_topic(self, rest: str) -> None:
        if rest:
            raise ValueError("Usage: /next")
        self.runtime.workspace.skills.get("learning-roadmap")
        learning = Learning(self.runtime.db)
        recommendation = Intelligence(self.runtime.workspace, self.runtime.db).personalization()[
            "learning"
        ]
        topic = recommendation["topic"]
        reason = (
            f"Ready because prerequisites are completed: {', '.join(TOPICS[topic]) or 'none'}.\n"
            f"Action: /learn explain {topic}\n"
            if topic in TOPICS
            else "All existing topics are complete. Apply them in a small evaluated capstone.\n"
        )
        text = (
            f"# Next learning step\n\n{topic}\n\n"
            f"Completed: {', '.join(sorted(learning.completed())) or 'none'}.\n"
            + reason
            + f"Why: {recommendation['why']}\n"
            + f"Estimated effort: {recommendation['estimated_effort']}\n"
            + f"Experiment: {recommendation['experiment']}\n"
            + "Practice a small example, then use /learn complete TOPIC "
            "only when you are ready. Progress has not been reset or auto-completed."
        )
        self.output(text)
        self.save_report("next", text)

    async def intelligence(self, command: str, rest: str) -> None:
        tokens = shlex.split(rest)
        cached, force = "--cached" in tokens, "--refresh" in tokens
        if cached and force:
            raise ValueError("Choose --cached or --refresh, not both")
        query = " ".join(t for t in tokens if t not in {"--cached", "--refresh"})
        refuse_secrets(query)
        workspace = self.runtime.workspace
        service = Intelligence(workspace, self.runtime.db)
        if command == "/skill":
            name, _, query = query.partition(" ")
            skills = [workspace.skills.get(name)]
            if name == "learning-roadmap" and not query:
                self.next_topic("")
                return
            report_name = f"skill-{name}"
            task = query or "Apply the selected skill to the existing workspace evidence."
        else:
            skills = service.skills_for(command)
            report_name = command.removeprefix("/")
            task = TASKS[command] + ("\nUser focus: " + query if query else "")
            if command == "/compare" and not query:
                raise ValueError("Usage: /compare TARGETS [--cached|--refresh]")
        refresh = not cached and (force or command in {"/latest", "/latestnews", "/latestfeatures"})
        question = (
            task + "\nRespect the skill output format. Cite evidence URLs and checked-at dates. "
            "Missing coverage is unknown, not evidence that no development occurred."
            "\nPersonalized learning: " + json.dumps(service.personalization())
        )
        policy = Intelligence.policy(skills)
        capacity = self.runtime.context_capacity(question, policy, "research")
        evidence_budget = capacity // 3 - len("\n<untrusted_evidence>\n\n</untrusted_evidence>")
        briefing = await self.measured(
            "intelligence:prepare",
            lambda: asyncio.to_thread(
                service.prepare,
                skills,
                refresh,
                force,
                min(10000, evidence_budget),
            ),
        )
        if (
            command in {"/compare", "/industry", "/skill"}
            and (self.settings.data / "chroma").exists()
        ):
            hits = await self.measured(
                "intelligence:cached-docs",
                lambda: asyncio.to_thread(self.rag().search, query or task, 3),
            )
            if hits:
                briefing.evidence += "\n\nCached documentation (ingestion date unverified):\n"
                briefing.evidence += RAG.evidence(hits)
                briefing.urls = sorted(set(briefing.urls) | {hit.url for hit in hits})
        self.output({"coverage": briefing.coverage, "refresh_issues": briefing.issues})
        if not briefing.evidence and command not in {
            "/compare",
            "/industry",
            "/skill",
            "/discover",
            "/howto",
        }:
            degraded = service.render_degraded(command, query, briefing, skills)
            self.console.print(Markdown(degraded))
            self.save_report(
                report_name,
                degraded
                + "\n\n## Refresh issues\n"
                + ("\n".join(briefing.issues) or "No source refresh failed."),
            )
            self.output(service.personalization())
            return
        evidence = briefing.evidence or (
            "No primary-source snapshots are available. Explain concepts conditionally using "
            "existing knowledge; do not claim current releases, prices or enterprise adoption."
        )
        if any(skill.name == "learning-roadmap" for skill in skills):
            evidence += "\n\nPersisted learning progress:\n" + json.dumps(
                Learning(self.runtime.db).roadmap()
            )
        try:
            answer = await self.answer(
                question,
                "research",
                evidence,
                policy,
            )
        except (ProviderError, ValueError, OSError, TimeoutError) as exc:
            degraded = service.render_degraded(command, query, briefing, skills)
            degraded += (
                "\n\n## Synthesis fallback\n"
                f"The configured model provider was unavailable ({type(exc).__name__}). "
                "Local evidence and established guidance were used instead."
            )
            self.console.print(Markdown(degraded))
            self.save_report(report_name, degraded)
            return
        learning_text = service.learning_summary(service.personalization())
        self.console.print(Markdown(learning_text))
        coverage = "\n".join(
            f"- {r['source']}: {r['status']}; included: {r['included_in_briefing']}; "
            f"checked {r['checked_at'] or 'never'}; {r['url']}"
            for r in briefing.coverage
        )
        text = (
            f"# {report_name}\n\n"
            f"Synthesis: {self.settings.profile.provider} / {self.settings.profile.model}\n\n"
            f"{answer}{learning_text}\n\n## Evidence coverage\n{coverage}\n\n"
            "## Refresh issues\n"
            + ("\n".join(briefing.issues) or "None recorded in this invocation.")
            + "\n\n## Retrieved sources\n"
            + "\n".join(briefing.urls)
        )
        self.save_report(report_name, text)

    async def startup_brief(self) -> None:
        service = Intelligence(self.runtime.workspace, self.runtime.db)
        packet = await asyncio.to_thread(service.startup, self.runtime.session.id)
        if packet["untrusted_evidence"] or packet["new_since_last_session"]:
            question = (
                packet["instruction"].replace(
                    "call briefing_seen with brief_id", "finish displaying the complete brief"
                )
                + "\nSections: "
                + ", ".join(packet["sections"])
                + "\nPersonalization: "
                + json.dumps(packet["personalization"])
                + "\nSession/coverage metadata: "
                + json.dumps(
                    {
                        key: packet[key]
                        for key in (
                            "first_session",
                            "last_session_at",
                            "more_unseen_changes",
                            "issues",
                        )
                    }
                )
                + "\nSource coverage (fetch freshness, not verified releases): "
                + json.dumps({row["source"]: row["status"] for row in packet["coverage"]})
                + "\nSnapshot excerpts may be abbreviated. Cite only supplied evidence."
            )
            capacity = self.runtime.context_capacity(question, mode="research")
            budget = capacity // 3 - len("\n<untrusted_evidence>\n\n</untrusted_evidence>")
            changes = json.dumps(packet["new_since_last_session"])
            if len(changes) + 2 > budget:
                raise ValueError("Startup changes exceed context budget; select a larger profile")
            evidence = changes + "\n\n" + packet["untrusted_evidence"][: budget - len(changes) - 2]
            try:
                answer = await self.answer(question, "research", evidence)
                if not answer.strip():
                    raise ProviderError("Startup synthesis was empty")
            except (ProviderError, ValueError, OSError, TimeoutError):
                self.console.print(Markdown(service.render_startup(packet)))
            self.console.print(Markdown(service.learning_summary(packet["personalization"])))
        else:
            self.console.print(Markdown(service.render_startup(packet)))
        service.acknowledge(packet["brief_id"])


def find_uv() -> str | None:
    found = shutil.which("uv")
    if found:
        return found
    candidates = [
        Path.home() / ".local" / "bin" / "uv.exe",
        Path(os.environ.get("APPDATA", str(Path.home())))
        / "Python"
        / "Python312"
        / "Scripts"
        / "uv.exe",
    ]
    return next((str(path) for path in candidates if path.is_file()), None)


async def interactive(app: Application) -> None:
    if not sys.stdin.isatty() or not app.console.is_terminal:
        raise ValueError(
            "Interactive mode requires a terminal. Open Git Bash/Ubuntu, "
            "or use 'command' or 'ask' for noninteractive execution."
        )
    completions = dict(COMPLETIONS)
    skill_names = dict.fromkeys(app.runtime.workspace.skills.items)
    completions["/skill"] = skill_names
    completions["/skills"] = {"list": None, "show": skill_names}
    for name in skill_names:
        completions.setdefault("/" + name, None)
    prompt: PromptSession[str] = PromptSession(
        history=InMemoryHistory(), completer=NestedCompleter.from_nested_dict(completions)
    )
    app.output("AI Intelligence Workspace — /help · Ctrl-D exits · history stays in RAM")
    state = app.runtime.workspace.status()
    app.output(
        f"Reused workspace: {state['memory_items']} memories, {len(state['skills'])} skills, "
        f"{state['reports']} reports. {len(state['due_sources'])} sources due. "
        "Local incremental check complete; no files regenerated or indexes rebuilt."
    )
    if state["missing_files"]:
        app.output("Missing central files (not regenerated): " + ", ".join(state["missing_files"]))
    app.output(
        f"Profile: {app.settings.profile_name} ({app.settings.profile.provider}). "
        "Startup reuses cached evidence; synthesis may use this profile. "
        "Use /doctor live to verify availability."
    )
    try:
        await app.startup_brief()
    except Exception as exc:
        display_error(app.console, exc)
        app.output("Startup synthesis incomplete; unseen changes remain unacknowledged.")
    while True:
        try:
            line = await prompt.prompt_async("ai-agent > ")
            if not await app.dispatch(line):
                break
        except EOFError:
            break
        except KeyboardInterrupt:
            app.output("Cancelled. Partial responses are not saved.")
        except Exception as exc:
            display_error(app.console, exc)


def display_error(console: Console, exc: Exception) -> None:
    if isinstance(exc, (ValueError, ProviderError)):
        text = str(exc).splitlines()[0][:300]
        # Never echo credential-looking content even when raised by a dependency.
        try:
            refuse_secrets(text)
        except ValueError:
            text = "Error detail withheld because it may contain a credential."
        console.print("Error: " + text, style="red", markup=False)
    elif isinstance(exc, (httpx.HTTPError, OSError, TimeoutError)):
        console.print(
            f"Network/IO operation failed ({type(exc).__name__}). Check endpoint and connectivity; "
            "company systems require VPN. No success assumed.",
            markup=False,
            style="red",
        )
    else:
        console.print(
            f"Operation failed ({type(exc).__name__}); no success assumed. "
            "Run doctor and check configuration. Details withheld to protect secrets.",
            markup=False,
            style="red",
        )


async def watch(app: Application, interval: int, once: bool) -> None:
    if not 300 <= interval <= 604800:
        raise ValueError("Watch interval must be between 300 seconds and 7 days")
    while True:
        try:
            await app.dispatch("/news refresh all")
        except Exception as exc:
            display_error(app.console, exc)
            if once:
                raise RuntimeError("One-shot watch failed; see source failures above") from exc
        if once:
            return
        await asyncio.sleep(interval)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Local-first AI Architect Agent")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--profile", default="local")
    parser.add_argument(
        "--yes", action="store_true", help="Explicitly approve tool/package actions"
    )
    sub = parser.add_subparsers(dest="action")
    for name in ("doctor", "setup", "install", "update"):
        child = sub.add_parser(name)
        if name == "doctor":
            child.add_argument("--live", action="store_true")
    child = sub.add_parser("ask")
    child.add_argument("question")
    child = sub.add_parser("command")
    child.add_argument("line")
    child = sub.add_parser("watch")
    child.add_argument("--interval", type=int, default=86400)
    child.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.action == "command" and not args.line.lstrip().startswith("/"):
        parser.error("command requires a slash command; use ask for chat prompts")
    console = Console()
    try:
        app = Application(Settings(args.project, profile=args.profile), console, args.yes)
        if args.action == "watch":
            asyncio.run(watch(app, args.interval, args.once))
        elif args.action == "ask":
            asyncio.run(app.dispatch(args.question))
        elif args.action == "command":
            asyncio.run(app.dispatch(args.line))
        elif args.action:
            line = "/" + args.action
            if args.action == "doctor" and args.live:
                line += " live"
            asyncio.run(app.dispatch(line))
        else:
            asyncio.run(interactive(app))
    except KeyboardInterrupt:
        console.print("Cancelled; partial responses not saved.")
        raise SystemExit(130) from None
    except Exception as exc:
        display_error(console, exc)
        raise SystemExit(1) from None
