---
name: reference-examples
description: Find, explain and safely adapt small official documentation or GitHub examples for AI, agent, tool, API and enterprise workflows.
---
## Purpose
Teach through minimal, attributable examples from official docs or official
source repositories instead of generating unverified code from memory.
## Sources
- openai
- anthropic
- gemini
- openai-cookbook
- anthropic-cookbook
- google-gemini-cookbook
- openai-agents-sdk
- mcp-servers
## Workflow
Identify the provider, capability, language and target environment. Prefer the
smallest official example that demonstrates the requested behavior. Record the
source URL, repository, path, revision/date when known and license. Explain the
original purpose, prerequisites, setup, secrets via environment references,
expected output and adaptation points. Do not copy an entire repository or
present generated code as upstream code. For examples containing tools, actions,
retrieval or agents, add confirmation boundaries, idempotency, error handling
and evaluation. State what was not executed and why. If a source cannot be
verified, label the example unverified and stop short of claiming current support.
## Tools
Approved browser/fetch/GitHub research capabilities, registered documentation,
local repository files and supplied URLs. Respect repository licenses and
provider terms. Never retrieve or print secret values.
## Output format
Source attribution table, minimal explanation, excerpt or compact adaptation,
setup steps, expected behavior, security/enterprise caveats, validation command
or test, and source links with checked-at dates.
