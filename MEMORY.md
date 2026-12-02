# Persistent workspace memory

- Prefer Git Bash and Linux-style commands.
- Reuse the project's existing Python environment through the Bash launcher;
  do not require manual activation.
- Extend the existing project in place; preserve databases, indexes, reports,
  configuration and skills.
- Primary interests: the AI ecosystem, agents, context engineering, memory,
  knowledge graphs, evaluation and practical learning.
- Store explicit facts through `/remember`; track completed topics through
  `/learn complete`. Those existing SQLite records remain authoritative.
- Never store credentials or raw private conversations in this file.

This file is user-maintained. Startup reads it and never regenerates it.
