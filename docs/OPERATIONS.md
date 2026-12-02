# Operations runbook

## Offline versus live

Offline: help/status, memories, saved sessions, learning roadmap/progress,
existing research diffs, metrics, context pruning, and document search after the
local embedding model is downloaded.

Live: generation on cloud profiles, initial model/embedding downloads, ingestion,
news refresh, package updates, approved MCP operations. Ollama generation needs
a locally running service and installed model, but no cloud API.

No company system is required for basic use. A timeout to a company endpoint is
often a VPN-routing issue; reconnect VPN before retrying. Authentication,
authorization, quota and application errors are not VPN failures.

## Diagnostics and failure handling

- `doctor`: Python/dependency versions, SQLite quick check, credential **presence**,
  configuration paths and privacy settings. It does not contact a model.
- `doctor --live`: Ollama service/model availability or a small cloud generation.
  Generation can be billed.
- Provider failures: verify configured model ID/deployment, key permissions,
  endpoint and quota. Response bodies are deliberately withheld because they
  may echo credentials or confidential input. No silent fallback or partial-save.
- Crawl failures: check the official URL manually, robots rules, static text,
  redirects and size limits. Use a narrower canonical registered root.
- Empty retrieval: ingest a source first; search doesn't silently use web or
  hallucinate an indexed document.
- Model output limit: increase `max_output_tokens` within the provider's limit,
  or request a smaller response. A truncated generation is not marked complete.
- Slow local generation: `timeout_seconds` is a total generation deadline, not
  just an idle socket timeout. Increase it in the chosen profile if needed.
  Model instruction-following depends on the installed model. Native Ollama
  `thinking` fields are not displayed; server defaults control reasoning.
  Reasoning can still consume generation tokens and latency.
- MCP failures: review executable/version, server schema, environment reference
  names, TLS, permissions and VPN as applicable. Discovery connections close;
  calls reconnect. A remote MCP transport has a 60-second operation deadline.

Unexpected errors are caught only at the CLI/watcher boundary and reported as
failures; details that could contain secrets are withheld. Prompt content is not
written to a debug log. Cancellation/EOF does not save partial replies.

## Retention and deletion

No transcript autosave. Explicit memories/sessions persist until deleted. News
snapshots retain the latest public text; diffs and aggregate usage persist until
administratively removed. TTL caches expire logically on read and are physically
pruned on writes; `/cache clear` physically clears cache rows.

The application is intended for one OS user. On shared machines, verify directory
ACLs and disk encryption before storing business information. Secret-pattern
checks do not replace access control or data classification.

`/forget` does not retract information already sent to a provider. Saved sessions,
response caches and vectors have independent lifecycles. SQLite secure_delete is
enabled, but WAL/backups/SSD storage may still retain old bytes; use encrypted
storage and follow your organization's deletion policy.

## Backup and recovery

1. Stop all agent/watch processes that access the selected profile.
2. Copy `.data/` (profile SQLite including any WAL/SHM, Chroma and shared models)
   to an encrypted, access-controlled backup; do not copy credentials.
3. Keep `config` and `uv.lock` with the application version.
4. Restore `.data/` beside `ai-agent` (or explicitly set `AI_AGENT_HOME`) and run `doctor`, `/memory show`,
   `/session list`, `/vector status`, and a known `/docs search`.

Do not copy an actively changing Chroma directory and assume a consistent backup.
For automated hot backups, implement coordinated snapshots first.

Older versions used the user's application-data `AIArchitect` directory.
For an existing installation, stop all agent/watch processes and copy its
profile folders into `.data/` before first launch; never merge/overwrite an
already populated profile. The original location is not deleted automatically.
Clones intentionally do not search other user directories or import their data.

## Updates and deployment

Run locked installs for reproducibility. `/update` intentionally changes `uv.lock`;
review the lock diff and rerun checks. No global dependencies are upgraded by the
agent runtime. The default Bash bootstrap reuses an existing uv executable or
Python module; if missing, it installs uv in an isolated bootstrap environment.
It selects the project's platform-specific Python directly; no activation is
required, and Windows/Linux environments are never shared.

No external server/client binaries, private integrations, scheduled tasks or
startup entries are installed automatically. Run the watcher visibly or register
an explicit Windows Task Scheduler task. For production distribution add the CI,
SBOM, dependency-vulnerability review and signed-artifact steps in the roadmap.
