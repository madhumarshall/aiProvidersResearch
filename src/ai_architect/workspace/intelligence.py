from __future__ import annotations

import hashlib
import http.client
import json
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from ai_architect.agents.learning import Learning
from ai_architect.agents.research import Research
from ai_architect.config.settings import Source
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
    "/discover": ("latest-features", "context-engineering"),
    "/howto": ("ai-guide",),
    "/providers": ("ai-guide", "latest-features", "api-guide"),
    "/enterprise": ("enterprise-ai", "industry-patterns", "evaluation-frameworks"),
    "/examples": ("reference-examples", "api-guide"),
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
        "Select at most FIVE important developments this week; fewer if evidence is weak. "
        "For each: what changed, why it matters, impact on AI systems and autonomous agents, "
        "and whether to learn it now. Prioritize significance, "
        "production relevance, evidence strength and my interests, not quantity or recency alone."
    ),
    "/industry": (
        "Explain evidenced patterns for agents, multi-agent systems, context, MCP, knowledge "
        "graphs, memory and evaluation. Focus on OpenAI, Anthropic, Microsoft, Google and "
        "LangGraph. Separate vendor guidance from independently evidenced adoption. "
        "Show current approach -> improved approach -> evidence for the shift. "
        "Do not generate an enterprise system."
    ),
    "/compare": "Compare the requested models, frameworks or technologies against requirements.",
    "/discover": (
        "Help me discover what I do not know: features, lesser-known capabilities and commands, "
        "MCP servers, frameworks, agent techniques, memory, context and optimization patterns. "
        "Select at most five useful discoveries, not a documentation dump. For each explain "
        "why it matters, practical usage, whether I should care, an alternative, an experiment "
        "and what to learn next. For optimizations show current approach -> improved approach "
        "-> evidence for industry direction; label unsupported shifts as hypotheses. "
        "Distinguish newly evidenced changes from established tips."
    ),
    "/howto": (
        "Teach practical Claude Code, Codex CLI and Copilot CLI usage: commands, workflows, "
        "lesser-known features, setup, MCP and context patterns. Translate cited documentation "
        "into copyable usage and an experiment. Verify command/version support; never invent "
        "flags or assume a feature is supported across all three products."
    ),
    "/providers": (
        "Explain and compare ChatGPT, Claude, Gemini, their APIs, coding CLIs, subscriptions "
        "and current capabilities. Separate chat products from APIs and developer tools. "
        "Use dated primary evidence and provide a practical task-specific example."
    ),
    "/enterprise": (
        "Explain enterprise AI adoption and give an evidence-based plan: use cases, data access, "
        "security, privacy, governance, human approval, evaluation, cost, rollout and operations. "
        "Distinguish verified adoption from proposed architecture and recommend a bounded pilot."
    ),
    "/examples": (
        "Find a minimal official documentation or official GitHub example for the requested AI "
        "capability. Explain what it demonstrates, how to adapt it, dependencies, risks and the "
        "validation step. Preserve upstream attribution and never copy a large repository."
    ),
}

INTERESTS = {
    "agentic ai": ("agentic", "agents", "agent systems"),
    "mcp": ("mcp", "model context protocol"),
    "context engineering": ("context", "context engineering"),
    "agent memory": ("memory", "memories"),
    "knowledge graphs": ("knowledge graph", "knowledge graphs", "knowledge-graphs", "graphrag"),
    "autonomous systems": ("autonomous", "autonomy"),
    "evaluation": ("evaluation", "evals", "evaluations"),
}
BRIEF_SECTIONS = (
    "New Since Last Session",
    "AI Industry Developments",
    "Framework Releases",
    "MCP Ecosystem",
    "Model Releases",
    "What Matters",
    "Industry Trends",
    "Relevant to Your Interests",
    "Recommended Learning",
    "Recommended Commands",
)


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

    def personalization(self) -> dict[str, Any]:
        rows = self.db.rows(
            "SELECT category,key,value FROM memories "
            "WHERE category IN ('interests','preferences','projects') "
            "ORDER BY updated_at DESC LIMIT 50"
        )
        text = (
            json.dumps(rows, ensure_ascii=False)
            + "\n"
            + self.workspace.documents.get("MEMORY.md", "")
        ).casefold()
        interests = [
            name
            for name, terms in INTERESTS.items()
            if any(re.search(r"\b" + re.escape(term) + r"\b", text) for term in terms)
        ]
        origin = "inferred from existing saved memory" if interests else "workspace defaults"
        interests = interests or list(INTERESTS)[:6]
        return {
            "interests": interests,
            "basis": origin,
            "learning": Learning(self.db).recommend(
                interests if origin == "inferred from existing saved memory" else []
            ),
        }

    @staticmethod
    def learning_summary(personalization: dict[str, Any]) -> str:
        recommendation = personalization["learning"]
        return (
            "\n\n## Recommended Learning\n"
            f"**{recommendation['topic']}** - {recommendation['why']}\n\n"
            f"Effort: {recommendation['estimated_effort']}.\n\n"
            f"Experiment: {recommendation['experiment']}"
        )

    def skills_for(self, command: str) -> list[Skill]:
        skills = [self.workspace.skills.get(name) for name in COMMAND_SKILLS[command]]
        if command in {"/latest", "/discover", "/whatmatters"}:
            # Source selection only; no new on-disk skill or configuration is generated.
            skills.append(
                Skill("ecosystem-coverage", "", tuple(s.name for s in self.workspace.sources))
            )
        elif command == "/howto":
            skills.append(
                Skill(
                    "cli-documentation",
                    "",
                    tuple(
                        s.name
                        for s in self.workspace.sources
                        if s.name in {"claude-code", "codex-cli", "copilot-cli"}
                    ),
                )
            )
        return skills

    def startup(self, session_id: str, refresh: bool = False) -> dict[str, Any]:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", session_id):
            raise ValueError("Invalid briefing session ID")
        key = "intelligence_brief:" + session_id
        existing = self.db.rows("SELECT value FROM workspace_state WHERE key=?", (key,))
        previous = self.db.rows(
            "SELECT value FROM workspace_state WHERE key='intelligence_last_seen'"
        )
        seen = json.loads(previous[0]["value"]) if previous else {"change_id": 0, "at": None}
        skills = [Skill("startup-coverage", "", tuple(s.name for s in self.workspace.sources))]
        briefing = self.prepare(skills, refresh and not existing, budget=4000)
        names = tuple(s.name for s in self.workspace.sources)
        condition = "source IN (" + ",".join("?" for _ in names) + ")" if names else "0"
        if existing:
            receipt = json.loads(existing[0]["value"])
        else:
            records = self.db.rows(
                f"SELECT id FROM changes WHERE id>? AND {condition} ORDER BY id LIMIT 10",
                (seen["change_id"], *names),
            )
            through = records[-1]["id"] if records else seen["change_id"]
            prepared_at = datetime.now(UTC).isoformat()
            receipt = {
                "after": seen["change_id"],
                "through": through,
                "last_session_at": seen["at"],
                "prepared_at": prepared_at,
                "acknowledged": False,
                "brief_id": hashlib.sha256(
                    f"{session_id}:{seen['change_id']}:{through}:{prepared_at}".encode()
                ).hexdigest(),
            }
            self.db.execute(
                "INSERT OR IGNORE INTO workspace_state VALUES (?,?)", (key, json.dumps(receipt))
            )
            receipt = json.loads(
                self.db.rows("SELECT value FROM workspace_state WHERE key=?", (key,))[0]["value"]
            )
        changes = self.db.rows(
            f"SELECT id,source,url,at,substr(diff,1,350) AS excerpt FROM changes "
            f"WHERE id>? AND id<=? AND {condition} ORDER BY id",
            (receipt["after"], receipt["through"], *names),
        )
        remaining = self.db.rows(
            f"SELECT COUNT(*) AS n FROM changes WHERE id>? AND {condition}",
            (receipt["through"], *names),
        )[0]["n"]
        return {
            "brief_id": receipt["brief_id"],
            "last_session_at": receipt["last_session_at"],
            "prepared_at": receipt["prepared_at"],
            "already_delivered": receipt["acknowledged"],
            "first_session": receipt["last_session_at"] is None,
            "new_since_last_session": changes,
            "more_unseen_changes": remaining,
            "untrusted_evidence": briefing.evidence,
            "coverage": briefing.coverage,
            "issues": briefing.issues,
            "personalization": self.personalization(),
            "sections": BRIEF_SECTIONS,
            "recommended_commands": ["/latest", "/whatmatters", "/trends", "/discover", "/howto"],
            "instruction": (
                "Present a concise AI INTELLIGENCE BRIEF now, without waiting for a question. "
                "Use the requested sections. Page diffs are signals, not proof of a release. "
                "First snapshots are baselines, not news. Cite URLs and checked-at dates. "
                "Separate established practical tips from newly verified developments. "
                "Select up to five significant items with why, practical impact, an action and "
                "an experiment. Do not fill missing categories with invented news. "
                "Include personalized next learning, why and estimated effort. "
                "After successfully displaying the brief, call briefing_seen with brief_id; "
                "never acknowledge an undisplayed or failed synthesis."
            ),
        }

    def acknowledge(self, brief_id: str) -> None:
        if not re.fullmatch(r"[a-f0-9]{64}", brief_id):
            raise ValueError("Invalid brief ID")
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT key,value FROM workspace_state WHERE key LIKE 'intelligence_brief:%'"
            ).fetchall()
            match = next(
                (
                    (row["key"], json.loads(row["value"]))
                    for row in rows
                    if json.loads(row["value"])["brief_id"] == brief_id
                ),
                None,
            )
            if match is None:
                raise ValueError("Brief ID not found; prepare the briefing before acknowledging it")
            key, receipt = match
            old = conn.execute(
                "SELECT value FROM workspace_state WHERE key='intelligence_last_seen'"
            ).fetchone()
            seen = json.loads(old["value"]) if old else {"change_id": 0, "at": ""}
            state = {
                "change_id": max(seen["change_id"], receipt["through"]),
                "at": max(seen["at"] or "", receipt["prepared_at"]),
            }
            conn.execute(
                "INSERT OR REPLACE INTO workspace_state VALUES ('intelligence_last_seen',?)",
                (json.dumps(state),),
            )
            receipt["acknowledged"] = True
            conn.execute(
                "UPDATE workspace_state SET value=? WHERE key=?", (json.dumps(receipt), key)
            )
            conn.execute(
                "DELETE FROM workspace_state WHERE key IN ("
                "SELECT key FROM workspace_state WHERE key LIKE 'intelligence_brief:%' "
                "ORDER BY json_extract(value,'$.prepared_at') DESC LIMIT -1 OFFSET 20)"
            )

    @staticmethod
    def render_startup(packet: dict[str, Any]) -> str:
        lines = ["# AI INTELLIGENCE BRIEF", "", "## New Since Last Session"]
        if packet["first_session"]:
            lines.append("First tracked session; existing material is a baseline, not new news.")
        if not packet["new_since_last_session"]:
            lines.append("No stored changes to show; this does not mean industry was unchanged.")
        for item in packet["new_since_last_session"]:
            excerpt = " ".join(
                line[1:]
                for line in item["excerpt"].splitlines()
                if line.startswith("+") and not line.startswith("+++")
            )[:180]
            lines.append(
                f"- **{item['source']}**: observed page change at {item['at']}. "
                f"{excerpt or 'Review the source before treating this as a release.'} "
                f"({item['url']})"
            )
        if packet["more_unseen_changes"]:
            lines.append(f"{packet['more_unseen_changes']} more changes remain for later briefs.")
        groups = {
            "AI Industry Developments": (
                "openai-news",
                "anthropic-news",
                "google-news",
                "microsoft-news",
                "groq-news",
                "meta-news",
                "xai-news",
            ),
            "Framework Releases": ("langgraph", "langchain", "pydantic", "agents-sdk", "semantic"),
            "MCP Ecosystem": ("mcp", "a2a"),
            "Model Releases": ("models",),
        }
        for title, identifiers in groups.items():
            lines += ["", "## " + title]
            matching = [
                row
                for row in packet["coverage"]
                if any(identifier in row["source"] for identifier in identifiers)
            ]
            observed = {item["source"] for item in packet["new_since_last_session"]}
            changed = [row for row in matching if row["source"] in observed]
            if changed:
                lines.extend(
                    f"- {row['source']}: change signal; verify significance above. "
                    f"Checked {row['checked_at']}; {row['url']}"
                    for row in changed[:3]
                )
            else:
                lines.append("No verified release in stored evidence; coverage may be incomplete.")
        personal = packet["personalization"]
        learning = personal["learning"]
        lines += [
            "",
            "## What Matters",
            "- Tool-mediated agent workflows, evaluation, observability and human approval are "
            "durable areas to assess before adding autonomy.",
            "- Long context, retrieval, memory and MCP solve different problems; compare them "
            "against the actual task rather than treating one as a universal replacement.",
            "",
            "## Industry Trends",
            "- Providers are converging on structured tool use, multimodal inputs and agent "
            "workflows, while product, API, CLI and enterprise availability remain distinct.",
            "- Treat these as established direction to validate, not fresh release evidence.",
            "",
            "## Relevant to Your Interests",
            ", ".join(personal["interests"]) + f" ({personal['basis']}).",
            "",
            "## Recommended Learning",
            f"**{learning['topic']}** — {learning['why']}",
            f"Effort: {learning['estimated_effort']}. Experiment: {learning['experiment']}",
            "",
            "## Recommended Commands",
            " · ".join(f"`{command}`" for command in packet["recommended_commands"]),
            "",
            "Cached evidence only; checked-at times are fetch times, not release dates.",
        ]
        stale = sum(row["status"] != "recent" for row in packet["coverage"])
        lines.append(
            f"Coverage: {len(packet['coverage'])} registered sources; {stale} missing/stale. "
            "Use `/discover --refresh` for a bounded public-source update."
        )
        lines.extend(packet["issues"])
        return "\n".join(lines)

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
        interests = self.personalization()["interests"]

        def relevance(source: Source) -> int:
            text = (source.name + " " + source.url).casefold()
            return sum(any(term in text for term in INTERESTS[interest]) for interest in interests)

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
            candidates.sort(key=lambda s: (attempts.get(s.name, {}).get("at", ""), -relevance(s)))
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
        available.sort(
            key=lambda row: (relevance(registry[row["source"]]), row["checked_at"]), reverse=True
        )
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

    def render_degraded(
        self,
        command: str,
        task: str,
        briefing: Briefing,
        skills: list[Skill],
    ) -> str:
        recent_reports = "\n\n".join(self.workspace.recent_reports)[:1800]
        knowledge = self.workspace.documents.get("KNOWLEDGE.md", "")[:1000]
        source_rows = [
            f"- {row['source']}: {row['status']}; checked {row['checked_at'] or 'never'}; "
            f"{row['url']}"
            for row in briefing.coverage[:10]
        ]
        active = ", ".join(skill.name for skill in skills)
        issues = "\n".join(f"- {issue}" for issue in briefing.issues) or "- None."
        return "\n".join(
            [
                f"# {command.removeprefix('/')} — Degraded Intelligence Report",
                "",
                f"Objective: {task or command}",
                f"Evidence path: available workspace reports, notes, cached snapshots and "
                f"durable model knowledge. Active skill outcome: {active}.",
                "",
                "## What changed?",
                (
                    "Fresh change evidence is incomplete or unavailable. No release, preview, "
                    "price or benchmark is asserted as current. The stored source state is "
                    "summarized below."
                ),
                *source_rows,
                "",
                "## Why does it matter?",
                "Agent quality increasingly depends on bounded tools, context selection, "
                "evaluation, observability, permissions and recovery rather than model "
                "choice alone. Missing freshness matters most for availability, pricing, "
                "new features and version-specific commands.",
                "",
                "## How do experts use it?",
                "Start with a narrow outcome, prefer primary sources, separate product/API/CLI "
                "capabilities, evaluate on representative work, keep human approval for "
                "high-impact actions, and instrument failure and cost. Use MCP as an "
                "interoperability option, not as a requirement for useful research.",
                "",
                "## What should I do next?",
                "1. Run a small task with one provider and one explicit evaluation.\n"
                "2. Compare the result with a cached or approved alternative when available.\n"
                "3. Recheck only the primary sources needed for the specific decision.\n"
                "4. Record the dated result; do not copy an unverified vendor headline.",
                "",
                "## Cached knowledge used",
                knowledge or "No central curated note was available.",
                "",
                "## Recent report context",
                recent_reports or "No prior report was available.",
                "",
                "## Coverage and tool issues",
                issues,
                "",
                "This is a useful partial baseline, not a claim of live completeness.",
            ]
        )

    @staticmethod
    def policy(skills: list[Skill]) -> str:
        return (
            "Meet the goal despite tool failures: use another source, cache or known baseline; "
            "label freshness and partial coverage. Always answer: what changed, why it matters, "
            "expert use and next action. Include alternatives, an action, an experiment, and "
            "next learning with why and effort. "
            "Distinguish verified new developments from established tips; cite dates and sources. "
            "Skills do not grant tool execution authority.\n\n"
            + "\n\n".join(skill.content for skill in skills if skill.content)
        )
