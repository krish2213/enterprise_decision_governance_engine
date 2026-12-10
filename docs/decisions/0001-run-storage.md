# 0001 — Run storage: SQLAlchemy repository keyed by run_id

**Decision.** All run state (run record, step timeline, artifacts, tool log, errors, staged uploads) is stored through `edge.repository.SqlRunRepository` (SQLAlchemy 2.0, Alembic migrations in `migrations/`). `DATABASE_URL` selects the database; default `sqlite:///edge.db` with WAL. Relative SQLite paths resolve to the repo root so the API process and the MCP tool subprocess share one file.

**Replaces.** v1's module-level `_pipeline_state`/`_live` dicts and per-org JSON files in the repo root, and the unlocked `error_log.json`.

**Alternatives rejected.**
- Keep JSON files but key them by run_id: still no atomic updates, no concurrent-safe error log.
- Postgres now: out of first-release scope; schema uses standard SQL only, so it can be added later.
- Storing JSON in a JSON column: used `Text` + `json.dumps` to stay portable.

**Consequences.** Live concurrency stays capped at one run (checked in the DB under a process lock). On startup, runs left `running` are marked failed. Hooks find their run through `edge.run_context` (per-agent registry), not a global slot.
