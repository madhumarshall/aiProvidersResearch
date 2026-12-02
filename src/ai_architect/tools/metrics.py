from __future__ import annotations

from typing import Any

from ai_architect.config.settings import Profile
from ai_architect.models.provider import Usage
from ai_architect.storage.database import Database


class Metrics:
    def __init__(self, db: Database) -> None:
        self.db = db

    def record(
        self,
        profile: Profile,
        usage: Usage,
        latency_ms: float,
        success: bool,
        cache_hit: bool = False,
    ) -> None:
        cost: float | None = None
        if cache_hit or profile.provider == "ollama":
            cost = 0.0
        elif profile.input_per_million is not None and profile.output_per_million is not None:
            cached_price = profile.cached_input_per_million
            if usage.cached_tokens == 0 or cached_price is not None:
                cost = (
                    (usage.input_tokens - usage.cached_tokens) * profile.input_per_million
                    + usage.cached_tokens * (cached_price or 0)
                    + usage.output_tokens * profile.output_per_million
                ) / 1_000_000
        self.db.execute(
            "INSERT INTO metrics(provider,model,latency_ms,input_tokens,"
            "output_tokens,cached_tokens,"
            "cost_usd,estimated,cache_hit,success) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                profile.provider,
                profile.model,
                latency_ms,
                usage.input_tokens,
                usage.output_tokens,
                usage.cached_tokens,
                cost,
                int(usage.estimated),
                int(cache_hit),
                int(success),
            ),
        )

    def tool(self, name: str, latency_ms: float, success: bool) -> None:
        self.db.execute(
            "INSERT INTO metrics(provider,model,latency_ms,input_tokens,output_tokens,cost_usd,"
            "estimated,success,tool_calls) VALUES ('tool',?,?,0,0,0,0,?,1)",
            (name, latency_ms, int(success)),
        )

    def summary(self) -> list[dict[str, Any]]:
        return self.db.rows(
            "SELECT provider,model,COUNT(*) AS requests,SUM(success) AS successes,"
            "SUM(input_tokens) AS input_tokens,SUM(output_tokens) AS output_tokens,"
            "SUM(cached_tokens) AS cached_tokens,SUM(cache_hit) AS response_cache_hits,"
            "SUM(estimated) AS estimated_requests,SUM(tool_calls) AS tool_calls,"
            "ROUND(AVG(latency_ms),1) AS avg_latency_ms, SUM(cost_usd) AS known_cost_usd,"
            "SUM(cost_usd IS NULL) AS unpriced_requests FROM metrics GROUP BY provider,model"
        )
