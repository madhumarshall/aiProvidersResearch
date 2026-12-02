# Architecture and design

## Boundaries

```mermaid
flowchart TD
    U[Interactive CLI / one-shot CLI / explicit watcher] --> C[Command dispatcher]
    C --> R[Runtime and task policies]
    R --> P[ModelProvider port]
    P --> H[Native HTTP streaming adapters]
    H --> O[Ollama / OpenAI / Anthropic / Google / Azure]
    R --> M[MemoryStore port / Session]
    M --> S[(SQLite WAL)]
    C --> K[RAG orchestrator]
    K --> W[Robots-aware public HTTPS fetcher]
    K --> E[Local MiniLM / embedding cache]
    K --> V[VectorStore port]
    V --> CH[(Chroma)]
    C --> N[Research snapshots and diffs]
    N --> W
    N --> S
    C --> A[Explicit approval]
    A --> MCP[MCP SDK stdio / Streamable HTTP]
    R --> T[Metadata-only metrics and response cache]
    T --> S
```

The model has no direct tool, shell or filesystem authority. Agents are task
policies around the same runtime, not expensive independent agent loops.
Research snapshots, learning progression and retrieval are deterministic local
services. Architecture/design/code/review output is streamed generation, not a
claim that a system was implemented or deployed.

## Folder structure

```text
aiResearchAgent\
  config\                   # profiles, documentation/news sources, MCP registry
  docs\                     # architecture, milestones, operations
  src\ai_architect\
    agents\                 # runtime, modes, learning, research
    cli\                    # interactive and headless entry points
    config\                 # validated configuration models
    memory\                 # MemoryStore port, SQLite adapter, bounded Session
    rag\                    # Embedder/VectorStore ports, MiniLM and Chroma adapters
    models\                 # ModelProvider port and native streaming adapter
    mcp\                    # transport registry and approved SDK client
    tools\                  # safe web fetcher, metrics, secret guardrail
    storage\                # SQLite migrations, TTL cache, schema.sql
  tests\                    # offline unit and integration tests
  pyproject.toml
  uv.lock
  requirements.txt
  Makefile
  README.md
```

The requested domain directories live inside one installable `src` package.
This avoids competing top-level import roots. Default Bash setup and launch are
in the repository-root `ai-agent`, adapted from the previous general-agent
Bash scripts. The PowerShell bootstrap remains an optional Windows fallback.

## Persistence model

| Table | Key | Purpose |
|---|---|---|
| memories | category, key | User-approved facts and preferences |
| sessions | UUID | Explicitly saved transcript, mode, summary and model metadata |
| learning | topic | Completed curriculum nodes |
| cache | namespace, content hash | Versioned response/embedding cache, TTL |
| metrics | integer ID | Success, usage, cached tokens, latency, tool count, cost |
| snapshots | source | Latest successfully fetched public text and content hash |
| changes | integer ID | Bounded source diff, old/new hashes, timestamp and URL |

`PRAGMA user_version=1` is the migration gate. Databases newer than the running
binary are rejected. Connections use transactions, bounded busy waits, WAL and
foreign-key checks. Queries use bound parameters. Schema initialization is
transactional; snapshot comparison plus update is one transaction.

`MemoryStore`, `ModelProvider`, `Embedder` and `VectorStore` isolate the replaceable
backends. PostgreSQL should implement memory/session/metrics repositories with
versioned migrations; Redis suits a distributed TTL cache, not the durable source
of truth. Qdrant should implement `VectorStore`, with a new collection per
embedding fingerprint. None is claimed implemented in this release.

## Memory strategy

Current turns stay in RAM; retained prompts have one shared character budget
covering system policy, explicit facts, prior summary, retrieved evidence, recent
complete turns and current input. A user message is never silently truncated.
Old turns are pruned from RAM at a second hard bound. `/context compress`
explicitly calls the chosen model, saves a bounded summary in RAM, and retains
the latest two turns. Summaries enter subsequent prompts as untrusted data.
Saving summaries/transcripts requires `/session save`.

The budget uses conservative character limits, **not an exact model tokenizer**.
Choose a profile budget below the model's real context window and reserve
generation capacity. The model context window is not inferred from its name.
Large summary jobs fail explicitly instead of pretending to summarize omitted
input. Add map/reduce summarization only when backed by evaluation.

## RAG strategy

1. Select an explicitly registered official source.
2. Resolve and reject every non-public IP; connect to a pinned IP with verified
   TLS and original hostname SNI (prevents DNS rebinding between check/connect).
3. Enforce registered HTTPS origin/path, response limits, robots and crawl delay.
   Redirects cannot leave the registered path. No cookies, proxy env, credentials,
   JavaScript execution, login automation or private/internal ingestion.
4. Strip navigation/script/style; chunk static text at 900 chars with 150 overlap.
   MiniLM's token window is finite; multilingual/code-heavy content may need a
   tokenizer-aware chunker in a future collection version.
5. Cache local embeddings by embedding fingerprint plus text hash; no remote
   embedding provider receives source text.
6. Upsert content-addressed Chroma chunks in batches, then remove obsolete IDs
   for that source. This is idempotent on successful runs. Chroma and SQLite are
   not a distributed transaction: interrupted upserts can leave extra chunks;
   rerun ingestion to reconcile. Do not run simultaneous ingestion of one source.
7. Retrieve cosine nearest neighbors, inject bounded excerpts as untrusted data,
   synthesize with URLs, show a deterministic source list.

The initial retriever has no calibrated confidence threshold, reranker or claim
verifier. The model is instructed to abstain, but prompt-injection resistance and
factual grounding are not guaranteed. A model cannot execute retrieved commands.
Only explicitly indexed documents are searched; `/docs` is not a live web search.

## Provider routing, caching and costs

One profile selects provider, endpoint, model, input budget, generation cap and
optional prices. Native adapters normalize SSE/NDJSON and input/output/cached
usage. HTTP errors, malformed streams, provider error events, token-limit stops
and missing completion markers fail explicitly; partial text is not committed as
a completed conversation. No automatic retries after partial generation or
silent cross-provider fallback. TLS verification stays enabled. Cloud redirects
are rejected, protecting authorization headers.

Stable system prefixes allow provider-managed prompt caching where available;
cached token counts are captured. Anthropic prompt-cache breakpoints are opt-in
in profile configuration. Response caching is off by default, TTL-bounded when
enabled, and keyed by the full messages, endpoint, model and profile configuration.
Only an enabled response cache persists generated text without `/session save`.
Embedding caches always contain only vectors and content hashes.

Token estimates are labeled if an API omits usage. Prices are user-configured,
not scraped guesses. Missing prices remain NULL and counted as unpriced;
cached-input pricing is required to price a request with cached tokens.
Cache hits have zero new model cost and tokens. Ollama API cost is zero, excluding
hardware/electricity. Provider billing may differ (reasoning, caching creation,
tools or minimums): recorded costs are estimates, never invoices.

## Trust and operational model

Single-user local process, not an authenticated multi-tenant server. API calls
and MCP are explicit capabilities, not a security sandbox. A malicious model
cannot directly invoke MCP, but a user can still approve an unsafe tool.
Secrets come from environment variables at invocation time, never from config,
source files, other workspaces or Config Server. Guardrails reject common secret
patterns; they do not detect every secret or confidential document.

Offline tests plus lint/type checks establish an engineering baseline, not
production certification. See operations and roadmap for live acceptance,
backup, supply-chain and evaluation requirements.
