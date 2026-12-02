from __future__ import annotations

import http.client
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from ai_architect.agents.research import Research
from ai_architect.storage.database import Database
from ai_architect.tools.metrics import Metrics
from ai_architect.workspace.files import Skill
from ai_architect.workspace.state import Workspace

COMMAND_SKILLS = {
    "/latest": ("latest-news", "latest-features", "mcp-ecosystem"),
    "/latestnews": ("latest-news",),
    "/latestfeatures": ("latest-features",),
    "/trends": ("trend-analysis",),
    "/whatmatters": ("trend-analysis",),
    "/industry": ("industry-patterns",),
    "/compare": ("model-comparison",),
}
TASKS = {
    "/latest": "Summarize evidenced AI news, model releases, framework updates and MCP updates.",
    "/latestnews": "Return AI news only, not a feature matrix or a learning roadmap.",
    "/latestfeatures": (
        "Report new capabilities for OpenAI, Anthropic, Google, Groq, Microsoft, Meta and xAI. "
        "Use an explicit unknown row for each provider without supporting evidence."
    ),
    "/trends": "Identify industry trends supported by longitudinal, cross-source evidence.",
    "/whatmatters": (
        "Select at most THREE important developments this week. Prioritize significance, "
        "production relevance, evidence strength and my interests, not quantity or recency alone."
    ),
    "/industry": (
        "Explain evidenced enterprise patterns for agents, autonomous systems, memory systems, "
        "knowledge graphs and context engineering. Do not generate an enterprise system."
    ),
    "/compare": "Compare the requested models, frameworks or technologies against requirements.",
}


@dataclass
class Briefing:
    evidence: str
    coverage: list[dict[str, Any]]
    issues: list[str]
    urls: list[str]


class Intelligence:
    def __init__(self, workspace: Workspace, db: Database) -> None:
        self.workspace = workspace
        self.db = db
        self.research = Research(db)
        self.metrics = Metrics(db)

    def prepare(
        self, skills: list[Skill], refresh: bool, force: bool = False, budget: int = 6000
    ) -> Briefing:
        if budget < 400:
            raise ValueError("Briefing evidence requires at least 400 characters of context")
        registry = {s.name: s for s in self.workspace.sources}
        names = list(dict.fromkeys(name for skill in skills for name in skill.sources))
        unknown = set(names) - registry.keys()
        if unknown:
            raise ValueError("Skill sources are not registered: " + ", ".join(sorted(unknown)))
        selected = [registry[name] for name in names]
        issues = []
        if refresh:
            candidates = selected if force else self.workspace.due(selected)
            attempts = {
                row["key"].removeprefix("research_attempt:"): json.loads(row["value"])
                for row in self.db.rows(
                    "SELECT key,value FROM workspace_state WHERE key LIKE 'research_attempt:%'"
                )
            }
            cutoff = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
            candidates = [
                s for s in candidates if force or attempts.get(s.name, {}).get("at", "") < cutoff
            ]
            candidates.sort(key=lambda s: attempts.get(s.name, {}).get("at", ""))
            for source in candidates[:3]:
                start = time.monotonic()
                success = False
                try:
                    self.research.refresh(source)
                    success = True
                except (ValueError, OSError, http.client.HTTPException) as exc:
                    issues.append(f"{source.name}: refresh failed ({type(exc).__name__})")
                finally:
                    self.metrics.tool(
                        f"intelligence:refresh:{source.name}",
                        (time.monotonic() - start) * 1000,
                        success,
                    )
                    self.db.execute(
                        "INSERT OR REPLACE INTO workspace_state VALUES (?,?)",
                        (
                            f"research_attempt:{source.name}",
                            json.dumps(
                                {
                                    "at": datetime.now(UTC).isoformat(),
                                    "success": success,
                                }
                            ),
                        ),
                    )
        placeholders = ",".join("?" for _ in names)
        snapshots = (
            {
                row["source"]: row
                for row in self.db.rows(
                    f"SELECT * FROM snapshots WHERE source IN ({placeholders})", tuple(names)
                )
            }
            if names
            else {}
        )
        due = {s.name for s in self.workspace.due(selected)}
        coverage = []
        available = []
        changes = self.research.changes()
        for source in selected:
            row = snapshots.get(source.name)
            if row and row["url"] != source.url:
                row = None
            coverage.append(
                {
                    "source": source.name,
                    "status": "missing"
                    if row is None
                    else "stale"
                    if source.name in due
                    else "recent",
                    "checked_at": row["checked_at"] if row else None,
                    "url": source.url,
                    "included_in_briefing": False,
                }
            )
            if row:
                available.append(row)
        today = datetime.now(UTC).date()
        window = (
            f"Observation window UTC: {today - timedelta(days=7)} through {today}. "
            "Checked-at dates are fetch times, NOT announcement dates.\n\n"
        )
        available.sort(key=lambda row: row["checked_at"], reverse=True)
        available = available[: max(1, (budget - len(window)) // 400)]
        slot = (budget - len(window)) // max(1, len(available)) - 2
        excerpts = []
        for row in available:
            observed = next(
                (r for r in changes if r["source"] == row["source"] and r["url"] == row["url"]),
                None,
            )
            header = (
                f"Source: {row['source']}\nURL: {row['url']}\nChecked: {row['checked_at']}\n"
                + (
                    f"Observed change {observed['at']}:\n"
                    if observed
                    else "No observed change in the last seven days; may be only a baseline.\n"
                )
            )
            room = slot - len(header) - len("\nSnapshot excerpt:\n")
            if room < 1:
                raise ValueError("Source metadata exceeds briefing budget; select a larger profile")
            change_text = observed["diff"][: room // 2] if observed else ""
            content_room = room - len(change_text)
            excerpts.append(
                f"{header}{change_text}\nSnapshot excerpt:\n{row['content'][:content_room]}"
            )
        included = {row["source"] for row in available}
        for item in coverage:
            item["included_in_briefing"] = item["source"] in included
        return Briefing(
            window + "\n\n".join(excerpts) if excerpts else "",
            coverage,
            issues,
            sorted({row["url"] for row in available}),
        )

    @staticmethod
    def policy(skills: list[Skill]) -> str:
        return (
            "Execute these local workspace skills. Use their workflows and output formats. "
            "They do not grant tool execution authority.\n\n"
            + "\n\n".join(skill.content for skill in skills)
        )
