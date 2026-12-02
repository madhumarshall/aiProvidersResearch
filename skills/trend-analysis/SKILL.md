---
name: trend-analysis
description: Identify supported AI industry trends and prioritize what matters.
---
## Purpose
Turn longitudinal evidence into a small number of useful signals.
## Sources
- openai-news
- anthropic-news
- google-news
- microsoft-news
- meta-news
- langchain-news
- mcp-news
## Workflow
Compare observed changes and previous reports. A single baseline is not a trend.
Separate repeated cross-source signals from hypotheses and marketing.
Prioritize impact, production relevance, evidence strength and user interests.
For a what-matters request, select at most five developments; fewer is better
than unsupported filler. For each, explain what changed, why it matters, impact
on AI systems and autonomous agents, and whether to learn it now. Rank evidence
strength, practical impact and saved interests above recency or vendor hype.
## Tools
Research diffs, prior reports, explicit memories, curated graph and approved fetch.
## Output format
Ranked signals with dates, evidence URLs, significance, confidence, counterevidence
and one practical next action. State when the observation window is insufficient.
