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
