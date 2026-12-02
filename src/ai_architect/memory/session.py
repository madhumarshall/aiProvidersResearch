from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from ai_architect.storage.database import Database
from ai_architect.tools.safety import refuse_secrets


@dataclass
class Message:
    role: str
    content: str

    def payload(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


@dataclass
class Session:
    id: str = field(default_factory=lambda: str(uuid4()))
    mode: str = "architect"
    messages: list[Message] = field(default_factory=list)
    summary: str = ""

    def context(self, budget: int) -> list[Message]:
        """Bound by characters, retain complete recent turns; never orphan an assistant."""
        selected: list[Message] = []
        used = 0
        for message in reversed(self.messages):
            if used + len(message.content) > budget:
                break
            selected.insert(0, message)
            used += len(message.content)
        while selected and selected[0].role != "user":
            selected.pop(0)
        return selected

    def save(self, db: Database, model: str) -> None:
        messages = json.dumps([m.payload() for m in self.messages])
        refuse_secrets(messages + self.summary)
        db.execute(
            "INSERT INTO sessions VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "mode=excluded.mode,model=excluded.model,messages=excluded.messages,summary=excluded.summary",
            (self.id, datetime.now(UTC).isoformat(), self.mode, model, messages, self.summary),
        )

    @classmethod
    def load(cls, db: Database, session_id: str) -> Session:
        rows = db.rows("SELECT * FROM sessions WHERE id=?", (session_id,))
        if not rows:
            raise ValueError("Session not found")
        row = rows[0]
        return cls(
            id=row["id"],
            mode=row["mode"],
            messages=[Message(**m) for m in json.loads(row["messages"])],
            summary=row["summary"],
        )
