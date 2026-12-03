# AI Architect Agent

A local-first, extensible Python CLI for architecture, research, learning,
documentation synthesis and design review. **Python 3.12+, SQLite, Chroma, local
MiniLM embeddings, six model API adapters, and opt-in MCP.**

## Persistent AI Intelligence Workspace

The existing application now starts by loading central workspace files, skills,
previous reports, the profile database and research MCP registrations. It checks
local fingerprints and source freshness without network access, model downloads,
configuration regeneration or index rebuilds. Existing architecture/coding
commands are retained, but the default session focus is research.

### Proactive intelligence

The existing launcher now sends an initial interactive prompt to the selected
native CLI. It calls `startup_briefing` and displays **AI INTELLIGENCE BRIEF**
without waiting for a question: changes since the last delivered session,
industry/framework/MCP/model updates, what matters, emerging patterns,
interest-relevant updates, recommended learning (why and estimated effort),
and recommended commands. The native host synthesizes evidence with its own
model/login; normal host usage charges may apply. No second model is called.

The standalone/Groq path uses the same existing application: it renders a local
brief immediately when evidence is absent, or uses its selected model to explain
cached evidence. Missing coverage remains explicitly unknown, never invented news.
`doctor`, setup, noninteractive queries, MCP server initialization and the bridge
preflight do not synthesize a brief or consume unseen updates.

Briefs reuse existing SQLite data, notes, reports, documentation and skills.
The existing `workspace_state` table stores only delivery/cursor metadata, not
another database, copied knowledge, transcripts or generated reports. A brief is
acknowledged only after display; failed synthesis leaves updates unseen.
At most ten stored change signals are included per startup, with remaining
backlog reported and retained for later briefs. Concurrent/older acknowledgements
cannot move the cursor backwards. At most twenty recent receipt records are
retained after acknowledgement. State remains isolated by the existing profile.

Cached-only startup is the default. Selecting the existing **public-refresh**
access option allows up to three due primary sources to be checked using existing
freshness/backoff rules. This is incremental research on startup/commands, not a
new always-on daemon or a claim of exhaustive live monitoring. The additional
primary sources are additive rows in existing `SOURCES.md`; no MCP configuration,
index or canonical skill directory is regenerated.

Bare `copilot`/`claude`/`codex` can load shared instructions, but an idle native
terminal needs a first model turn to render the brief. Use the existing launcher
for an automatic first turn. Instruction files alone cannot force it.

| Command | Intelligence behavior |
|---|---|
| `/discover` | Useful features, MCPs, frameworks, agent/memory/context techniques and optimizations; why, practical use, whether to care, alternatives and an experiment |
| `/whatmatters` | Up to five evidence-backed developments; what changed, system/agent impact and whether to learn now |
| `/industry` | Evidenced OpenAI/Anthropic/Microsoft/Google/LangGraph patterns; distinguish guidance from actual adoption |
| `/howto Claude Code` | Practical Claude Code, Codex CLI or Copilot CLI commands, workflows, setup, MCP and context usage, with version/source caveats |
| `/providers enterprise agents` | Compare ChatGPT, Claude and Gemini products, APIs, developer tools and limitations |
| `/enterprise customer support` | Build a governed enterprise AI use-case, architecture, evaluation and rollout recommendation |
| `/examples tool calling Python` | Find a minimal official docs or GitHub example and explain safe adaptation |

These are command adapters over the existing skills and `intelligence_briefing`
MCP tool, not new canonical workflows. All briefings include next learning, why
and estimated effort. Interests are inferred read-only from saved memory; no
preferences or topic completions are inferred and saved automatically. Context,
knowledge-graph and autonomous-system topics extend the existing roadmap without
resetting progress. Recommendations compare current -> improved approaches and
require evidence before claiming industry adoption.

Shared entry points: `AGENTS.md`, `MEMORY.md`, `KNOWLEDGE.md`, `SOURCES.md`,
`skills/` and `reports/`. Codex uses the central `AGENTS.md`; `CLAUDE.md` and
`.github/copilot-instructions.md` point to it rather than duplicating content.
Start your installed Claude Code, Codex CLI or Copilot CLI in this project folder
and follow the shared startup instructions. This does not install/authenticate
those CLIs or turn them into model API backends. Their native slash-command
registries remain separate from this Python app's commands.

```text
/workspace show
/skills
/latest --cached
/latestnews
/latestfeatures
/whatmatters --cached
/discover --cached
/howto Copilot CLI --cached
/providers enterprise agent development
/enterprise customer support agent
/examples structured output Python
/trends --cached
/industry --cached
/compare LangGraph versus Semantic Kernel --cached
/next
/skill context-engineering Explain relevance selection --cached
/reports list
/graph enable
/graph node "MCP" technology
/graph link "MCP" enables "Tool Access" https://modelcontextprotocol.io/docs/
/graph show "MCP"
```

Sixteen first-class `skills/*/SKILL.md` workflows define purpose, sources, workflow,
tools and output format. `/latest`, `/latestnews` and `/latestfeatures` reuse
snapshots checked within six hours, fetching at most three due sources per call.
Failed attempts have a ten-minute retry backoff; repeated calls can cover the
remaining sources. `--cached` skips source refresh, while `--refresh` forces a
bounded check. Other intelligence commands use stored evidence unless explicitly
refreshed. Coverage and failures are shown even when a briefing is incomplete;
cloud synthesis can still make a model API call under `--cached`.

Completed briefings are saved as content-addressed Markdown reports. Identical
report bodies are not duplicated; existing reports are never overwritten.
Startup loads a bounded selection of previous reports and keeps all reports on
disk. `/workspace reload` picks up edited notes/skills/MCP configuration without
restarting. No central Markdown file, skill or configuration is generated by
startup; missing files are reported.

Existing SQLite profile isolation is preserved. Central notes, skills and reports
are shared across providers; a cloud request receives bounded excerpts of that
workspace context. Keep the workspace private when reports contain personal
information. `--cached` disables source refresh, not cloud model transmission.

The optional graph is off by default. Explicit node/link commands store typed
concepts, frameworks, technologies and patterns with relationship provenance in
the existing SQLite database. `/graph disable` preserves relationships.
Use `user` as provenance only for an explicitly user-curated assertion.
The additive v1-to-v2 migration keeps existing memory, learning, sessions,
snapshots, caches and metrics. It does not touch Chroma.

## Start (portable checkout — Git Bash / Ubuntu)

`bash ./ai-agent` opens a provider menu: **Copilot, Claude, Codex or Groq**.
Gemini and the original standalone/local agent remain explicit options.
It no longer silently opens an Ollama conversation.

All application scripts, configuration, skills, notes and managed runtime state
live inside this folder. The launcher finds its own folder, not a hard-coded
drive or current working directory. No other agent folder or shared script is
required. Existing Python/uv executables can be reused as bootstrap tools.

```bash
cd aiResearchAgent
bash ./ai-agent
```

The first launch prepares a missing/broken virtual environment from `uv.lock`,
then shows the provider menu. Internet is needed for the
first dependency installation. Install Git Bash (Windows) or Bash (Ubuntu) and
either uv or a working bootstrap Python first. Setup provisions Python 3.12 if
it is unavailable. It never installs/authenticates a model provider or starts
Ollama. Choosing a native CLI starts its configured research bridge, subject to
that CLI's trust and approval controls. No manual Python activation is needed.

For explicit setup with lint, typing and tests, or noninteractive use:

```bash
bash ./ai-agent setup
bash ./ai-agent standalone
bash ./ai-agent command "/workspace show"
bash ./ai-agent command "/memory show"
bash ./ai-agent --profile openai
```

Optional short command, run once from the checkout in Git Bash or Ubuntu:

```bash
alias ai-agent="bash '$PWD/ai-agent'"
ai-agent
```

This alias lasts for the current shell; recreate it after moving the folder.
Alternatively invoke the launcher by its new full path from any directory.
Use the launcher for slash commands: it prevents Git Bash from converting them
into Windows paths. Optional PowerShell setup delegates to the same launcher:
`.\scripts\setup.ps1`.

`.venv/`, `.uv-bootstrap/` and `.runtime/` hold installed dependencies, optional
bootstrap uv, managed Python downloads and tool caches. Windows and Ubuntu/WSL
use separate environments when sharing a checkout. Re-run setup after a move if
an interpreter/dependency is unavailable; virtual environments are not a portable
binary distribution and should never be committed.

**Clone versus folder copy:** a Git clone includes committed central notes,
skills, configuration and reports. Private SQLite memory/sessions/metrics,
Chroma indexes and embedding models live under ignored `.data/`; they do not
travel through Git. To continue that private state on another machine, stop the
agent/watchers and copy `.data/` alongside the checkout. A full folder copy keeps
it already. Review notes/reports before committing; never commit credentials.
Model services/binaries and credentials remain machine prerequisites: use local
Ollama or register cloud keys on each machine. Native Claude Code/Codex/Copilot
still need their own installation/login; start them in this checkout to load
the same central context.

## Native CLI bridge (Copilot / Claude Code / Codex / Gemini)

Adapted from the existing general-agent bridge pattern, but self-contained here.
The native CLI supplies its model and existing login. This MCP server exposes
research workspace capabilities, not a second model loop; no additional model
API key is needed for bridge use.

```bash
bash ./ai-agent
bash ./ai-agent bridge
bash ./ai-agent bridge doctor
bash ./ai-agent bridge launch --cli copilot
bash ./ai-agent bridge launch --cli claude --tool-profile read
bash ./ai-agent bridge launch --cli codex --tool-profile full --allow-writes
bash ./ai-agent bridge launch --cli gemini --tool-profile full --allow-writes --allow-network
```

The menu selects Copilot, Claude, Codex, Groq, Gemini or the existing standalone
agent. Native CLI choices then ask what research access to enable.
Install/log in to the chosen native CLI separately; missing
CLIs are reported, never silently installed. Launch checks that the installed
CLI advertises required options before attempting integration.

| Tool profile | Capabilities |
|---|---|
| `lean` (default) | Eleven core tools: context, startup brief/delivery checkpoint, skill search/load, memory search, report list/read, intelligence evidence, learning roadmap and cached documentation; plus one tool per loaded skill |
| `read` | Lean plus curated graph search and usage metrics |
| `full` | Read tools; `--allow-writes` additionally exposes memory saving, deduplicated report saving, learning completion and graph links |

Each loaded root `skills/<name>/SKILL.md` registers a deterministic
`skill_<name>` MCP tool (hyphens become underscores). For example,
`/latest-features` calls `skill_latest_features`, and `/api-guide` calls
`skill_api_guide`. The tools reuse the existing `Intelligence`, memory, reports,
learning and optional graph implementations; they return workflows, existing
dated snapshots, coverage and saved context for the host to explain.
They do not generate or execute Python/SQL/shell scripts, recreate databases,
rebuild indexes or call another model. Missing evidence is reported as unknown.
New skill tools are discovered on server restart, not generated during a request.
Copilot tool-snapshot caching is disabled for `ai_research` only, so a stale host
catalog cannot hide newly registered skill tools. Stored research/documentation
caches remain enabled and untouched.
If the MCP or a tool fails, the agent reports the degraded layer and continues
with another approved tool, cached evidence, prior reports or established model
knowledge. It never improvises database-access commands. Native host tools remain
governed by host permissions; these instructions are not a shell sandbox.

The launcher performs a real MCP handshake, tool listing and `workspace_context`
call before launching a native CLI. It does not prepare/acknowledge a startup
brief. If that preflight fails, it still launches the native CLI in degraded
mode with local notes, skills and reports, while avoiding the failed MCP.
To check the backend without starting a model session:

```bash
bash ./ai-agent bridge test
```

`--allow-network` additionally permits bounded public source refresh through
`intelligence_briefing(refresh=true)` and requires `full --allow-writes`, because
refresh stores snapshots. Default calls reuse existing evidence. Documentation
retrieval requires an existing index and complete local embedding model; it
never downloads models or creates/rebuilds collections. Graph links require the
graph to have been explicitly enabled in the standalone CLI.

Skill tools already return their workflows; use `skills_search` for discovery
and `skill_load` only for separate inspection. Thin discovery
adapters in `.agents/skills/` (Copilot/Codex) and `.claude/skills/` (Claude) point
to the canonical root `skills/` workflows, without duplicating their content.
Type `/` in Copilot or Claude to find skills such as `/ai-guide`, `/api-guide`,
`/latest-features`, `/model-comparison` and `/learning-roadmap`. Codex discovers
the `.agents/skills/` catalog using its own skill UI. The Python CLI also
supports `/<skill-name>` completion/execution. Gemini can use MCP skill discovery.
Built-in host commands still belong to the host, not this Python app.
Ask normally too, for example "What matters in AI this week?"
The model synthesizes evidence and can save the completed report when persistence
has been explicitly enabled.

**Direct Copilot startup:** from the checkout root, simply run `copilot`.
After you trust the folder, Copilot discovers the portable `.github/mcp.json`
registration, which starts `bash ./ai-agent bridge serve` in cached/read-only
mode, with its working directory explicitly bound to `${COPILOT_SESSION_CWD}`.
Shared instructions direct the first turn to load workspace context.
The host model follows these instructions; there is no separate model call or
background synthesis. If you decline folder trust, the workspace MCP is not
loaded. Research-only repository settings disable the known unrelated
`atlassian`, `dbhub`, `datadog`, `kubernetes`, `database-readonly` and `computer-use`
MCPs in this workspace; the menu launcher passes the same restrictions for its
session, including before folder trust. Global registrations are not edited.
GitHub remains available for research. Other personal/plugin tools remain
controlled by your Copilot configuration; unknown future server names are not
automatically blocked by this named denylist.
No global trust settings or approval bypass flags are changed by this project.

When launched through the menu, Copilot receives a session-only
`--additional-mcp-config` override for the selected access; Claude receives
`--mcp-config --strict-mcp-config`; Codex receives session `--config` overrides.
Their generated config lives under ignored `.data/bridge/`, is content-addressed,
and is regenerated for the current checkout/interpreter only when needed.
**Gemini uses project `.gemini/settings.json`**: launch/install merges only the
`ai_research` entry, preserving other settings, and refuses an unrelated server
name collision or malformed JSON. That machine-specific file is ignored and
excluded from distributions. `GEMINI.md` is a thin pointer to central instructions.
`bridge install --cli NAME` prepares the same registration without launching.
No global provider config, instruction file, login or account is overwritten.

The bridge never enables approval bypass, executes arbitrary shell tools, deletes
knowledge, forwards company MCPs or calls a model. Native CLI permissions and
other native MCP registrations remain under that CLI's control; this is not a
sandbox for its own tools. Enabling writes is an operator opt-in, not proof of
per-call human approval: persist only user-requested facts and completed reports.
Metrics record bridge tool calls/latency; native model tokens/costs remain in the
host CLI. Shared private context returned by tools can be transmitted to that
CLI's model provider.

Compatibility: Copilot flags are checked against this installed build; Gemini
registration follows its upstream configuration reference. Claude/Codex option
handling is capability-checked on launch but requires installed CLIs to exercise
live. The test suite verifies real stdio MCP handshake/calls, profiles, persistence,
registration preservation and argument construction without billing a model.

### Groq API option

Menu option 4 uses the existing streaming Python workspace with the `groq`
profile, not Ollama and not a separate Groq CLI. It requires `GROQ_API_KEY` in the
environment and fails explicitly if missing; there is no fallback to another
provider. The default model is configurable in `config/profiles.toml`; verify its
availability for your account. API calls may incur charges.

You can also select it explicitly:

```bash
bash ./ai-agent bridge groq
```

For Windows, register the key using the hidden PowerShell prompt below, replacing
only `OPENAI_API_KEY` with `GROQ_API_KEY`; then reopen Git Bash so it inherits the
user environment. Never paste the key into chat or put it in this repository.
On Ubuntu, use a hidden shell prompt (value stays in this terminal's environment):

```bash
read -r -s -p 'Groq API key: ' GROQ_API_KEY; printf '\n'
export GROQ_API_KEY
bash ./ai-agent
```

Groq API reference: https://console.groq.com/docs/overview

Sources: [Copilot MCP](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/extend-with-mcp),
[Claude CLI](https://code.claude.com/docs/en/cli-reference),
[Codex configuration](https://developers.openai.com/codex/config-reference),
[Gemini configuration](https://github.com/google-gemini/gemini-cli/blob/main/docs/reference/configuration.md).

### Choose a model (standalone Python CLI only)

The explicit standalone mode's default profile is local Ollama. Install Ollama separately from its official
distribution, then explicitly download a model appropriate to your RAM/VRAM:

```bash
ollama pull qwen3:4b
ai-agent doctor --live
```

Alternatively, configure a cloud profile in `config\profiles.toml`. Model IDs,
deployment names and prices change; verify them against your account. No account,
subscription, Ollama service, or model is silently installed or billed by setup.

Only Windows credential registration needs PowerShell, to store the key in your
Windows user environment. Paste it only at this hidden prompt:

```powershell
$t = Read-Host 'Paste OpenAI key' -MaskInput
[Environment]::SetEnvironmentVariable('OPENAI_API_KEY', $t, 'User')
$env:OPENAI_API_KEY = $t
Remove-Variable t
```

Requires PowerShell 7 for `-MaskInput`. Replace **only** `OPENAI_API_KEY` with
`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, or `AZURE_OPENAI_API_KEY` for the other
providers. `$t` is literal PowerShell syntax; do not replace it with a credential.
No `.env` loading is used. `.env.example` could not be created because organization
content policy blocks that filename. Configuration contains variable names only.
Then reopen Git Bash so it inherits the variable and run:

```bash
bash ./ai-agent --profile openai
```

## First session

```text
/help
/doctor
/models
/model switch openai
/mode architect
/architecture Build an ATS screening agent with human approval and audit trails
/remember preferences explanation simple-with-examples
/learn roadmap
/learn explain llms
/learn complete llms
/learn next
/sources
/ingest mcp 3
/docs search tool calling
/docs ask Compare tool calling across OpenAI, Anthropic and Google
/news refresh openai-news
/changes 7
/weekly-report
/session save
/metrics
/costs
```

**Cloud routing transmits your bounded conversation, remembered facts, summary and
explicitly retrieved evidence to that provider.** Profiles have separate databases,
vectors and sessions. Switching profiles starts a new session. `/model compare`
explicitly makes two requests, without adding them to the active conversation.

## CLI and operations

`/help` is the authoritative command reference. Commands also work noninteractively:

```bash
ai-agent --profile local ask "Explain RAG evaluation"
ai-agent command "/learn roadmap"
ai-agent --yes command "/ingest mcp 2"
ai-agent doctor
ai-agent doctor --live
```

`--yes` explicitly approves package changes, crawls, MCP connections/calls and
deletions for that invocation. Do not use it with untrusted commands. Without it,
noninteractive operations requiring approval fail rather than hanging.

`/setup` creates/checks local storage and reports configuration; Python/uv
bootstrapping necessarily happens before Python starts. `/install` performs
`uv sync --locked`; `/update` upgrades the lock then syncs, both with approval.
Restart after dependency changes. `uv.lock` is the dependency source of truth;
`requirements.txt` is an editable-install compatibility entry, not a second lock.
Makefile targets: `install`, `setup`, `update`, `doctor`, `run`, `test`, `lint`,
`typecheck`, `check`. Windows users without Make can run the corresponding uv
commands directly.

### Continuous research

No hidden background service is installed. Explicit, cancellable tracking:

```bash
ai-agent watch --interval 86400
ai-agent watch --once
```

The watcher polls registered **news landing pages**, observes robots.txt, stores a
baseline followed by bounded textual diffs, and continues subsequent cycles after
reporting per-source failures. One-shot failures return exit code 1. It does not
silently crawl whole sites or claim that landing-page changes prove release changes.
Use Windows Task Scheduler with the second command (working directory this project)
for durable daily checks. Run `/weekly-report` to synthesize the last seven days.
The first successful poll is a baseline, not a detected update.

### Documentation and RAG

Sources cover OpenAI, Anthropic, Gemini, LangGraph, LangChain, Semantic Kernel,
MCP, A2A and Microsoft AI Foundry. Research also covers Microsoft AI, Meta,
CrewAI and AutoGen. Source URLs are editable and are not assumed eternally valid.

`/ingest SOURCE [PAGES]` explicitly crawls 1–25 pages within the registered HTTPS
origin/path. Robots exclusions, off-scope redirects, private addresses, large
responses, and JS-only/blocked pages produce errors; update a registered source
after verifying its new official URL. No browser-login or anti-bot bypass.

Text is cleaned and chunked with overlap; MiniLM runs on CPU locally. Its first
use downloads an approximately 80 MB public ONNX model, with the embedding
library's integrity check. Document text is not sent to an embedding service.
Subsequent use is offline after dependencies/model are downloaded. `/docs search`
is local; `/docs ask` sends retrieved text to the selected generation provider.
The output includes source URLs even if the model fails to cite correctly.
Retrieval is similarity-based, not a guarantee of relevance or truth.

### MCP registration

Edit `config\mcp.toml` using its commented examples, then:

```text
/mcp register
/mcp list
/mcp connect filesystem
/mcp test github
/mcp call filesystem list_directory {"path":"C:\\your\\approved\\folder"}
```

Registration is configuration-only. Connection discovers tools, then closes.
Every connection and tool call requires explicit approval. MCP arguments/results
are not automatically sent to a model or saved. The SDK handles stdio and
Streamable HTTP transports; no shell expansion. Pin third-party server versions
in real deployments instead of running floating `npx` packages. A stdio server
runs with your OS identity and can access anything that identity can: this is
**not a sandbox**. Approve only trusted executables and narrow filesystem roots.

Research MCP priority is filesystem, GitHub, browser, fetch, then memory.
Use the commented examples and approved, version-pinned executables or URLs.
Custom aliases declare a research `category`. Non-research registrations are
preserved in configuration but excluded from this workspace's client.
No enterprise-specific MCP setup or credentials are imported from other workspaces.

## Data, memory and privacy

Default data is `<workspace>/.data/<profile>`; shared MiniLM model files are in
`.data/models/`. `/status` prints the actual path. `AI_AGENT_HOME` explicitly
overrides the data root; `AI_AGENT_CONFIG` explicitly selects another profile
configuration (sources/MCP resolve beside it). Leave both unset for a fully
folder-local workspace. The launcher selects its checkout regardless of your
current directory. `--project` explicitly selects another workspace.

Session conversation and command history stay in RAM. `/session save` is explicit;
`/session list`, `load ID`, `delete ID`, `new` manage it. `/remember` stores only
explicit facts, in projects/interests/preferences/learning/discussions categories.
`/forget CATEGORY KEY` removes one memory, **not** copies already saved in
sessions, caches or previously sent to providers. `/cache clear` removes both
response and embedding caches. `/vector clear` removes document vectors after
approval. `/context clear` affects RAM only.

SQLite is not encrypted. Use a protected per-user directory and OS disk encryption.
Do not share the data directory between untrusted users. Secret-pattern rejection
is a guardrail, not a DLP guarantee: never paste credentials into chat or memory.
There is no blanket raw-prompt telemetry. Metrics contain model, counts, timing
and estimated costs, never prompts, keys, or response bodies.

## Validation

For a Windows/WSL shared tree, rerun the Bash launcher's `setup` command to run
all checks in the correct OS-specific environment. Direct uv/Make commands below
assume a native, non-shared environment.

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest -q
uv build
```

Offline tests exercise native provider stream protocols with mock transports,
SQLite transactions, memory isolation, learning prerequisites, context budgets,
cache behavior, real local Chroma persistence using deterministic test vectors,
research diffing and an actual local MCP handshake. They do not prove cloud model
availability, live-site compatibility, answer quality or company-server access.
`doctor` is offline by default; `doctor --live` checks Ollama models or makes one
potentially billable cloud generation.

The supplied local profile allows up to 600 seconds for CPU inference. A local
model can still exceed that deadline on grounded/document-heavy prompts even if
short chat works; select a faster model or a cloud profile in that case. Retrieval
and model answer quality are separate acceptance checks.

See [architecture](docs/ARCHITECTURE.md), [implementation milestones and roadmap](
docs/ROADMAP.md), [operations](docs/OPERATIONS.md), and the executable
[database schema](src/ai_architect/storage/schema.sql).
