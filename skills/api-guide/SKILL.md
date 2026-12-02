---
name: api-guide
description: Learn and compare OpenAI, Anthropic, Google and Groq APIs with practical SDK examples.
---
## Purpose
Teach safe, practical API usage rather than generating a large application.
## Sources
- openai
- anthropic
- gemini
## Workflow
Identify the provider and programming language from the request; default examples
to Python when unspecified. Verify current official endpoints, SDK methods, model
availability and feature support before claiming an example is current.
Explain authentication through environment references, request/response structure,
streaming, tool calling and structured outputs as relevant. Distinguish declaring
a tool from executing it, and include approval boundaries for side effects.
Cover timeouts, rate limits, retries, token costs and secrets only as relevant.
Compare providers explicitly without assuming identical API semantics.
If live documentation is unavailable, label examples unverified and identify the
official page to check. Never claim a sample was run unless it was.
## Tools
Existing documentation index, approved primary documentation fetch, workspace
knowledge and reports. Groq reference: https://console.groq.com/docs/overview
Never read or print API key values; examples reference environment variables only.
## Output format
What the API does, minimal SDK example, how to run it, important differences and
failure modes, source links and freshness. Include prices only when verified.
