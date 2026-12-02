from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from ai_architect.config.settings import Settings, Source
from ai_architect.mcp.client import MCPClient
from ai_architect.storage.database import Database
from ai_architect.tools.metrics import Metrics
from ai_architect.workspace.files import Reports, Skills, read_local
from ai_architect.workspace.graph import KnowledgeGraph

CENTRAL_FILES = ("AGENTS.md", "MEMORY.md", "KNOWLEDGE.md", "SOURCES.md")


class Workspace:
    def __init__(self, settings: Settings, db: Database) -> None:
        self.settings = settings
        self.db = db
        self.reports = Reports(settings.project)
        self.graph = KnowledgeGraph(db)
        self.reload()

    def reload(self) -> None:
        root = self.settings.project
        documents = {
            name: read_local(root / name, root) for name in CENTRAL_FILES if (root / name).is_file()
        }
        skills = Skills(root / "skills")
        mcp = MCPClient(self.settings.config_dir / "mcp.toml", Metrics(self.db), research_only=True)
        sources = self.settings.sources()
        report_paths = self.reports.paths()
        recent_reports = {
            str(path.relative_to(self.reports.root)): read_local(path, root)
            for path in report_paths[:3]
        }
        tracked = {**documents, **skills.files}
        for path in report_paths:
            stat = path.stat()
            tracked[f"reports/{path.relative_to(self.reports.root)}"] = (
                f"{stat.st_size}:{stat.st_mtime_ns}"
            )
        for path in (
            self.settings.config_path,
            self.settings.config_dir / "sources.toml",
            self.settings.config_dir / "mcp.toml",
        ):
            if path.exists():
                tracked[f"config/{path.name}"] = read_local(path, path.parent)
        old = {r["path"]: r["digest"] for r in self.db.rows("SELECT * FROM workspace_files")}
        current = {
            name: hashlib.sha256(content.encode()).hexdigest() for name, content in tracked.items()
        }
        changed_files = sorted(name for name, digest in current.items() if old.get(name) != digest)
        removed_files = sorted(set(old) - set(current))
        with self.db.connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO workspace_files VALUES (?,?)",
                ((name, current[name]) for name in changed_files),
            )
            conn.executemany(
                "DELETE FROM workspace_files WHERE path=?", ((name,) for name in removed_files)
            )
        self.documents = documents
        self.skills = skills
        self.mcp = mcp
        self.sources = sources
        self.report_paths = report_paths
        self.recent_reports = recent_reports
        self.changed_files = changed_files
        self.removed_files = removed_files

    def due(self, sources: list[Source] | None = None) -> list[Source]:
        checked = {
            r["source"]: (r["url"], r["checked_at"])
            for r in self.db.rows("SELECT source,url,checked_at FROM snapshots")
        }
        cutoff = datetime.now(UTC) - timedelta(hours=6)
        due = []
        for source in self.sources if sources is None else sources:
            previous = checked.get(source.name)
            if not previous or previous[0] != source.url:
                due.append(source)
                continue
            at = datetime.fromisoformat(previous[1])
            if at.tzinfo is None:
                at = at.replace(tzinfo=UTC)
            if at < cutoff:
                due.append(source)
        return sorted(due, key=lambda s: checked.get(s.name, ("", ""))[1])

    def status(self) -> dict[str, Any]:
        return {
            "root": str(self.settings.project),
            "central_files": sorted(self.documents),
            "missing_files": [name for name in CENTRAL_FILES if name not in self.documents],
            "skills": sorted(self.skills.items),
            "reports": len(self.report_paths),
            "recent_reports": list(self.recent_reports),
            "memory_items": self.db.rows("SELECT COUNT(*) AS n FROM memories")[0]["n"],
            "database": str(self.db.path),
            "cached_document_index": (self.settings.data / "chroma").exists(),
            "mcp_servers": list(self.mcp.servers),
            "excluded_mcp_servers": self.mcp.excluded,
            "graph_enabled": self.graph.enabled,
            "changed_files": self.changed_files,
            "removed_files": self.removed_files,
            "due_sources": [s.name for s in self.due()],
            "startup_network": False,
            "indexes_rebuilt": False,
        }

    def context(self, limit: int) -> str:
        sections = list(self.documents.items())
        sections.extend(
            (f"Previous report: {name}", text) for name, text in self.recent_reports.items()
        )
        if self.graph.enabled:
            sections.append(("Curated relationships", json.dumps(self.graph.search(limit=8))))
        if not sections:
            return ""
        per_section = max(0, limit // len(sections) - 100)
        return "\n".join(
            f"{name}:\n{text[:per_section]}"
            + ("\n[excerpt; full file remains on disk]" if len(text) > per_section else "")
            for name, text in sections
        )[:limit]
