from __future__ import annotations

import difflib
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

from ai_architect.config.settings import Source
from ai_architect.storage.database import Database
from ai_architect.tools.web import WebFetcher


class Research:
    def __init__(self, db: Database, web: WebFetcher | None = None) -> None:
        self.db = db
        self.web = web or WebFetcher()

    def refresh(self, source: Source) -> dict[str, str]:
        pages = self.web.crawl(source, max_pages=1)
        if not pages:
            raise ValueError("No research content fetched")
        content = pages[0].text
        digest = hashlib.sha256(content.encode()).hexdigest()
        now = datetime.now(UTC).isoformat()
        with self.db.connect() as conn:
            old = conn.execute("SELECT * FROM snapshots WHERE source=?", (source.name,)).fetchone()
            status = "baseline"
            if old:
                if old["url"] != source.url:
                    status = "rebaseline (source URL changed)"
                elif old["content_hash"] == digest:
                    status = "unchanged"
                else:
                    status = "changed"
                    diff = "\n".join(
                        difflib.unified_diff(
                            old["content"].splitlines(),
                            content.splitlines(),
                            fromfile="previous",
                            tofile="current",
                            n=2,
                        )
                    )[:16000]
                    conn.execute(
                        "INSERT INTO changes(source,url,at,old_hash,new_hash,diff) "
                        "VALUES (?,?,?,?,?,?)",
                        (source.name, source.url, now, old["content_hash"], digest, diff),
                    )
            conn.execute(
                "INSERT OR REPLACE INTO snapshots VALUES (?,?,?,?,?)",
                (source.name, source.url, digest, content, now),
            )
        return {"source": source.name, "status": status, "checked_at": now, "url": source.url}

    def changes(self, days: int = 7) -> list[dict[str, Any]]:
        if not 1 <= days <= 365:
            raise ValueError("days must be between 1 and 365")
        since = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        return self.db.rows(
            "SELECT source,url,at,diff FROM changes WHERE at>=? ORDER BY at DESC LIMIT 50", (since,)
        )

    def status(self) -> list[dict[str, Any]]:
        return self.db.rows("SELECT source,url,checked_at FROM snapshots ORDER BY source")

    def evidence(self, days: int = 7, limit: int = 12000) -> str:
        changes = self.changes(days)
        return "\n\n".join(f"{r['source']} | {r['at']} | {r['url']}\n{r['diff']}" for r in changes)[
            :limit
        ]
