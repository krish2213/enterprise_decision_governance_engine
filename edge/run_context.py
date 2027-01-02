"""Per-run context for pipeline callbacks and CrewAI hooks.

Replaces v1's single module-level `_live` dict: hooks look up the context of the
agent that fired them, so state is always keyed by run_id.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from edge import stop
from edge.activity import LINES_KEY

logger = logging.getLogger("edge")


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


class RunContext:
    def __init__(self, run_id: str, org_name: str, repo):
        self.run_id = run_id
        self.org_name = org_name
        self.repo = repo
        self.active_agent: str | None = None
        self.pending_tool_starts: dict[str, str] = {}
        self.state: dict = {
            "current_agent": None,
            "current_stage": "initializing",
            "timeline": [],
            LINES_KEY: True,
            # Decision 0012: the outcome decided by code, before and after the review.
            "initial_outcome": None,
            "outcome": None,
            "review_status": None,
            "review_error": None,
        }

    def flush(self) -> None:
        self.repo.set_state(self.run_id, self.state)

    def set_agent(self, agent_id: str) -> None:
        self.state["current_agent"] = agent_id
        self.active_agent = agent_id
        self.flush()

    def log_stage(self, label: str) -> None:
        """Write a stage change; a stop that was asked for takes effect here."""
        stop.check(self.repo, self.run_id)
        self.state["current_stage"] = label
        self.state["timeline"].append({"stage": label, "timestamp": now_utc()})
        self.flush()

    def emit(
        self, agent_id: str, tool: str, detail: str, kind: str = "tool", data: dict | None = None
    ) -> None:
        self.repo.add_step(self.run_id, agent_id, tool, detail, kind, data)


_lock = threading.Lock()
_by_agent: dict[int, RunContext] = {}


def register(agent, ctx: RunContext) -> None:
    with _lock:
        _by_agent[id(agent)] = ctx


def unregister_run(ctx: RunContext) -> None:
    with _lock:
        for key in [k for k, v in _by_agent.items() if v is ctx]:
            del _by_agent[key]


def lookup(agent) -> RunContext | None:
    """Context of the run that owns `agent`. If the framework passed a copy of the
    agent, fall back to the only active run (live concurrency is capped at one)."""
    with _lock:
        ctx = _by_agent.get(id(agent))
        if ctx is not None:
            return ctx
        runs = {id(v): v for v in _by_agent.values()}
        if len(runs) == 1:
            return next(iter(runs.values()))
        if len(runs) > 1:
            logger.warning("hook could not match agent to a run; %d runs active", len(runs))
        return None
