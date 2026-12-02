# Implementation plan, milestones and future roadmap

## Implemented milestones

1. **Foundation:** Python 3.12+, uv environment and lock, packaging, validated
   credential-free profiles, SQLite schema gate, per-profile storage and
   explicit memory/session APIs.
2. **Runtime:** native streaming adapters for five providers, bounded context,
   explicit compression, metadata-only observability, optional response cache,
   five agent modes and provider/model comparison.
3. **Knowledge and learning:** local MiniLM embeddings, versioned Chroma index,
   bounded robots-aware ingestion, URL-bearing retrieval/synthesis, prerequisite
   roadmap and completion tracking.
4. **Research and integrations:** source baselines, content hashes and diffs,
   explicit polling watcher, stored-change weekly/trend synthesis, approved
   stdio/HTTP MCP discovery and calls.
5. **Delivery:** interactive slash completion/RAM history/Markdown, headless
   commands, shared bootstrap, operations guide, offline tests and build checks.

These are implementation milestones, not a claim that external accounts,
company integrations or model quality have been validated.

## Acceptance before relying on it for work

1. Pick a verified current model/deployment and set its credential locally, or
   install/start Ollama and explicitly download the configured model.
2. Run `doctor --live` and a small generation in every provider you intend to use.
3. Ingest a small, approved source and verify citation correctness manually.
4. Observe baseline and a later refresh; verify changes against the official page.
5. Approve one read-only MCP tool from a version-pinned server with least privilege.
6. Run a representative evaluation set for architecture quality, retrieval
   relevance, provider comparison accuracy and prompt-injection resilience.
7. Configure OS encryption, backup/retention, dependency scanning and budget alerts.

## Roadmap (not implemented)

| Stage | Deliverable | Exit criterion |
|---|---|---|
| Quality | Golden RAG set, groundedness and architectural rubric | Measured retrieval/answer baseline and regression gates |
| Retrieval | Tokenizer-aware chunks, hybrid search, reranking, calibrated abstention | Improvement over baseline with citation coverage |
| Research | RSS/releases/API adapters, semantic diffs, full article tracking | Fewer cosmetic alerts, timestamped reproducible evidence |
| Backends | PostgreSQL memory/session adapter, Redis cache, Qdrant vectors | Contract tests pass against each supported backend |
| Tools | Typed tool policies, workspace diffs, isolated execution | Explicit approval, OS sandbox, rollback, injection tests |
| Enterprise | Managed secrets, audit sink, tenant isolation, RBAC | Independent threat review and policy enforcement tests |
| Operations | Signed releases, SBOM, CI matrix and automated upgrades | Reproducible signed artifacts and documented recovery drill |
| Learning | Diagnostic assessments and spaced repetition | Validated mastery scoring instead of self-reported completion |

Multi-agent orchestration is intentionally deferred: research/architect/tutor/
reviewer/coding currently share one controlled runtime. Add independent agents
only when task-level evaluation demonstrates value above the latency and cost.
