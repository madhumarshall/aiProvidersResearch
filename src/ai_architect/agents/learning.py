from datetime import UTC, datetime

from ai_architect.storage.database import Database

TOPICS: dict[str, tuple[str, ...]] = {
    "llms": (),
    "rag": ("llms",),
    "mcp": ("llms",),
    "agentic-ai": ("llms", "mcp"),
    "multi-agent": ("agentic-ai",),
    "memory": ("rag", "agentic-ai"),
    "evaluation": ("rag",),
    "observability": ("evaluation", "agentic-ai"),
    "context-engineering": ("rag", "agentic-ai"),
    "knowledge-graphs": ("rag",),
    "autonomous-systems": ("agentic-ai", "evaluation"),
}


class Learning:
    def __init__(self, db: Database) -> None:
        self.db = db

    def completed(self) -> set[str]:
        return {r["topic"] for r in self.db.rows("SELECT topic FROM learning")}

    def roadmap(self) -> list[dict[str, object]]:
        done = self.completed()
        return [
            {
                "topic": t,
                "completed": t in done,
                "ready": all(p in done for p in prerequisites),
                "prerequisites": ", ".join(prerequisites),
            }
            for t, prerequisites in TOPICS.items()
        ]

    def next(self) -> str:
        done = self.completed()
        return next(
            (
                t
                for t, prerequisites in TOPICS.items()
                if t not in done and set(prerequisites) <= done
            ),
            "All topics complete; revisit evaluation and build a capstone project.",
        )

    def complete(self, topic: str) -> None:
        if topic not in TOPICS:
            raise ValueError(f"Unknown topic. Choose: {', '.join(TOPICS)}")
        if not set(TOPICS[topic]) <= self.completed():
            raise ValueError("Complete prerequisite topics first")
        self.db.execute(
            "INSERT OR REPLACE INTO learning VALUES (?,?)", (topic, datetime.now(UTC).isoformat())
        )

    def recommend(self, interests: list[str]) -> dict[str, object]:
        aliases = {
            "agentic ai": "agentic-ai",
            "mcp": "mcp",
            "context engineering": "context-engineering",
            "agent memory": "memory",
            "knowledge graphs": "knowledge-graphs",
            "autonomous systems": "autonomous-systems",
            "evaluation": "evaluation",
        }
        targets = {aliases[name] for name in interests if name in aliases}
        done = self.completed()

        def needed(topic: str, target: str) -> bool:
            return topic == target or any(needed(topic, p) for p in TOPICS[target])

        ready = [
            topic
            for topic, prerequisites in TOPICS.items()
            if topic not in done and set(prerequisites) <= done
        ]
        if not ready:
            return {
                "topic": "capstone",
                "why": "All current topics are complete; apply them together.",
                "estimated_effort": "2-4 hours (estimate)",
                "experiment": "Evaluate a small memory-enabled MCP agent on ten repeatable tasks.",
            }
        topic = max(ready, key=lambda t: sum(needed(t, target) for target in targets - done))
        experiments = {
            "llms": "Compare the same task with vague versus explicit instructions.",
            "rag": "Retrieve three local passages and check whether each supports the answer.",
            "mcp": "Inspect an existing read-only MCP tool schema and make one approved call.",
            "agentic-ai": "Trace one agent loop and mark every tool approval boundary.",
            "multi-agent": "Compare one agent with a planner/reviewer on five identical tasks.",
            "memory": "Compare session context with an explicit saved preference across restarts.",
            "evaluation": "Build ten test questions with expected evidence and failure criteria.",
            "observability": "Compare tool latency, token usage and errors on five tasks.",
            "context-engineering": "Compare full history with relevance-filtered context.",
            "knowledge-graphs": "Model five sourced relationships; compare with vector retrieval.",
            "autonomous-systems": "Add a stopping rule and approval gate to an agent workflow.",
        }
        related = [
            name for name, target in aliases.items() if target in targets and needed(topic, target)
        ]
        return {
            "topic": topic,
            "why": (
                "Prerequisites are complete. This advances " + ", ".join(related)
                if related
                else "This is the next prerequisite-ready step in your saved roadmap."
            ),
            "estimated_effort": "45-90 minutes (estimate)",
            "experiment": experiments[topic],
        }
