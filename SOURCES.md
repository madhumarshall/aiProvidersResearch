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
| pydantic-ai | news | https://github.com/pydantic/pydantic-ai/releases |
| openai-agents-sdk | news | https://github.com/openai/openai-agents-python/releases |
| langgraph-releases | news | https://github.com/langchain-ai/langgraph/releases |
| langchain-releases | news | https://github.com/langchain-ai/langchain/releases |
| semantic-kernel-releases | news | https://github.com/microsoft/semantic-kernel/releases |
| mcp-releases | news | https://github.com/modelcontextprotocol/python-sdk/releases |
| a2a-releases | news | https://github.com/a2aproject/A2A/releases |
| openai-models | docs | https://platform.openai.com/docs/models |
| anthropic-models | docs | https://platform.claude.com/docs/en/about-claude/models/overview |
| gemini-models | docs | https://ai.google.dev/gemini-api/docs/models |
| claude-code | docs | https://code.claude.com/docs/en/cli-reference |
| codex-cli | docs | https://developers.openai.com/codex/cli/reference |
| copilot-cli | news | https://github.com/github/copilot-cli/releases |
| mcp-servers | docs | https://github.com/modelcontextprotocol/servers |
| agent-memory | docs | https://docs.langchain.com/oss/python/langgraph/memory |
| evaluation-frameworks | docs | https://docs.langchain.com/langsmith/evaluation |
| openai-cookbook | docs | https://github.com/openai/openai-cookbook |
| anthropic-cookbook | docs | https://github.com/anthropics/anthropic-cookbook |
| google-gemini-cookbook | docs | https://github.com/google-gemini/cookbook |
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

Startup and discovery reuse these existing registrations. Startup is cached-only
unless public refresh was explicitly enabled for the host session; that mode
checks at most three due sources using the existing refresh/backoff mechanism.
No background scheduler, model/index rebuild or additional connector is created.
