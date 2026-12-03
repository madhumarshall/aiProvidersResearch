---
name: latest-features
description: Compare newly evidenced capabilities across seven AI providers.
---
## Purpose
Identify meaningful new capabilities, not generic vendor headlines.
## Sources
- openai-news
- anthropic-news
- google-news
- groq-news
- microsoft-news
- meta-news
- xai-news
## Workflow
Cover OpenAI, Anthropic, Google, Groq, Microsoft, Meta and xAI. Compare stored
old/new evidence. Verify capability, availability and preview versus GA status.
If a provider has no supporting evidence, mark it unknown rather than inventing
an update. Do not infer benchmarks or prices.
## Tools
Prefer the existing `ai_research` MCP tool `skill_latest_features`. It reads
stored snapshots/diffs through the existing implementation. If it is unavailable,
use `docs_search`, `report_read`, other approved retrieval, the canonical skill
workflow and known product state. Never generate SQL/Python/shell scripts to read
databases or recreate a missing store. The standalone CLI executes the same skill
through its existing research code and returns a partial report when coverage is
limited.
## Output format
Table: provider, capability/change, availability, practical impact, evidence URL
and checked-at time. Follow with the most important limitations and coverage gaps.
