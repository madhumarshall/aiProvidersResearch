# Research sources

`config/sources.toml` remains the existing authoritative source registry.
Its OpenAI, Anthropic, Google/Gemini, Microsoft, Meta, LangChain, LangGraph,
CrewAI, AutoGen, Semantic Kernel, MCP and A2A registrations are reused unchanged.

The additional primary sources below extend that registry without regenerating
configuration. Existing TOML entries win on a name collision. Only rows in the
marked block are executable source registrations. URLs can move: blocked pages
and off-scope redirects are reported, never bypassed or silently substituted.

<!-- sources:start -->
| Name | Kind | URL |
|---|---|---|
| groq-news | news | https://groq.com/blog/ |
| xai-news | news | https://x.ai/news/ |
| graphrag | docs | https://microsoft.github.io/graphrag/ |
| context-engineering | docs | https://docs.langchain.com/oss/python/langchain/context-engineering/ |
<!-- sources:end -->

## Freshness and coverage

Latest commands reuse snapshots checked within six hours and refresh at most
three due sources per invocation. Run again to check the next due sources, use
`--refresh` to force a bounded check, or `--cached` to skip source network access.
Cloud generation can still contact the selected model provider.
Use `/news refresh NAME` for one specific source. Coverage lists distinguish
missing/stale snapshots, failed refreshes and observed changes.

A first snapshot is a baseline, not a release announcement. Landing-page text
changes are signals for review, not proof that a model or feature was released.
Current model prices, capabilities and enterprise adoption require direct
supporting evidence.
