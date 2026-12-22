# 0008 — Build the LangGraph workflow in the first release

**Date:** 2026-12-21 (owner decision; the alternative, a plain Python state machine, was offered and declined).

**Decision.** Phase 5b moves into the first release. The outer workflow is a LangGraph graph: collect → score → debate → arbiter → report and outreach → approval interrupt → CRM push. The 7 CrewAI agents are wrapped as nodes (hard rule 2). Checkpoints live in the run database (Postgres checkpointer in production, SQLite locally), keyed by `run_id`, so a run waiting for approval survives a Render restart. Approve resumes the graph; reject ends it.

**Why.** It matches the target architecture, makes the approval pause durable across restarts on a host without a persistent disk, and keeps each step's state inspectable.

**Costs.** New dependencies (`langgraph`, its Postgres and SQLite checkpointers, `psycopg`), a little memory, and a refactor of `main.py` into node functions. No extra LLM calls.

**Risks.** CrewAI-inside-LangGraph is unproven here: a short spike comes first (CLAUDE.md), covering hooks, the tool log and the MCP subprocess inside a node.

## Update 2026-12-22 (Phase C as built)

**Graph.** `analyse → approval (interrupt) → crm_push | rejected`. All 7 agents and the deterministic steps (Python score recompute, evidence verification, arbiter) run inside the `analyse` node, which calls the existing `main.main`. They are not split into one node per agent because stage 1's five agents share one MCP tool-server session, which takes tens of seconds to start; splitting it would start the tool server several times per run on a 0.1-CPU host. The agents are unchanged (hard rule 2). Finer nodes can come later if the tool server moves in-process.

**Durability.** The checkpoint is written when the graph pauses at `approval`, under `thread_id = run_id`, in the run database (`SqliteSaver` locally, `PostgresSaver` with a small `psycopg-pool` in production). Tests simulate a restart by closing the checkpointer and resuming from a fresh one. A run still `running` when the server restarts is failed at startup as before (the analysis itself is not resumed mid-way); a run in `awaiting_approval` is untouched.

**Decision first, then resume.** `Workflow.decide` validates the decision, records it in `decisions` (one per run, enforced by a unique key, so two clicks cannot both win) and in `audit_log`, then resumes the graph. Approve pushes the lead and records `crm_push` with its result; a failed push leaves the run `completed` with the failure shown in `pipeline.crm` and the audit log. Reject sets the run to `rejected`; nothing is pushed.

**Dependencies (pinned):** `langgraph 1.3.5`, `langgraph-checkpoint-sqlite 3.2.0`, `langgraph-checkpoint-postgres 3.3.0` (MIT); transitive `psycopg-pool 3.3.4` (LGPL-3.0-only), `ormsgpack`, `sqlite-vec`. No extra LLM calls.
