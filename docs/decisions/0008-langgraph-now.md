# 0008 — Build the LangGraph workflow in the first release

**Date:** 2026-12-21 (owner decision; the alternative, a plain Python state machine, was offered and declined).

**Decision.** Phase 5b moves into the first release. The outer workflow is a LangGraph graph: collect → score → debate → arbiter → report and outreach → approval interrupt → CRM push. The 7 CrewAI agents are wrapped as nodes (hard rule 2). Checkpoints live in the run database (Postgres checkpointer in production, SQLite locally), keyed by `run_id`, so a run waiting for approval survives a Render restart. Approve resumes the graph; reject ends it.

**Why.** It matches the target architecture, makes the approval pause durable across restarts on a host without a persistent disk, and keeps each step's state inspectable.

**Costs.** New dependencies (`langgraph`, its Postgres and SQLite checkpointers, `psycopg`), a little memory, and a refactor of `main.py` into node functions. No extra LLM calls.

**Risks.** CrewAI-inside-LangGraph is unproven here: a short spike comes first (CLAUDE.md), covering hooks, the tool log and the MCP subprocess inside a node.
