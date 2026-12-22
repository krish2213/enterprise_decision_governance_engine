"""LangGraph outer workflow: analyse -> approval (interrupt) -> CRM push.

`analyse` runs the whole agent pipeline (`main.main`: all 7 CrewAI agents plus the
deterministic scoring, evidence verification and arbiter). It is one node because the
agents share one MCP tool-server session, which takes tens of seconds to start; see
docs/decisions/0008-langgraph-now.md.

A run that finishes analysis ends in `awaiting_approval`. The graph is checkpointed in
the run database under thread_id = run_id, so a waiting run survives a restart. A human
decision (`Workflow.decide`) is recorded first, then the graph resumes: approve pushes
the lead to the CRM, reject ends the run. A failed push is recorded, never hidden.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

logger = logging.getLogger(__name__)

AWAITING = "awaiting_approval"
DECISIONS = ("approve", "reject")
MAX_ACTOR_LEN = 100


class DecisionRefused(ValueError):
    """The decision is invalid, or the run cannot be decided now."""


class RunNotFound(DecisionRefused):
    """No run with this id."""


class DecisionConflict(DecisionRefused):
    """The run is not waiting for a decision (failed, running or already decided)."""


class RunState(TypedDict, total=False):
    run_id: str
    org_name: str
    principal_name: str
    status: str
    decision: dict
    crm: dict


# ── checkpointers (one per database URL per process) ────────────────────────
_lock = threading.Lock()
_savers: dict[str, tuple[Any, Any]] = {}  # url -> (saver, closeable)


def _libpq_url(url: str) -> str:
    for prefix in ("postgresql+psycopg://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix) :]
    return url


def make_checkpointer(url: str | None = None):
    """A LangGraph checkpointer on the run database (SQLite or Postgres)."""
    from edge.db import database_url

    url = url or database_url()
    with _lock:
        if url in _savers:
            return _savers[url][0]
        if url.startswith("sqlite"):
            import sqlite3

            from langgraph.checkpoint.sqlite import SqliteSaver
            from sqlalchemy.engine import make_url

            path = make_url(url).database or ":memory:"
            conn = sqlite3.connect(path, check_same_thread=False)
            saver, closeable = SqliteSaver(conn), conn
        else:
            from langgraph.checkpoint.postgres import PostgresSaver
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            pool = ConnectionPool(
                conninfo=_libpq_url(url),
                min_size=0,
                max_size=2,
                kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
                check=ConnectionPool.check_connection,
                open=True,
            )
            saver, closeable = PostgresSaver(pool), pool
        saver.setup()
        _savers[url] = (saver, closeable)
        return saver


def reset_checkpointers() -> None:
    """Close all checkpointer connections (tests; simulates a process restart)."""
    with _lock:
        for _saver, closeable in _savers.values():
            try:
                closeable.close()
            except Exception:
                logger.warning("checkpointer close failed", exc_info=True)
        _savers.clear()


# ── default node implementations ────────────────────────────────────────────
def default_analyse(org_name: str, principal_name: str, run_id: str, repo) -> None:
    from main import main

    main(org_name, principal_name, run_id=run_id, repo=repo)


def _score_and_verdict(repo, run_id: str) -> tuple[float | None, str | None]:
    review = repo.get_artifact(run_id, "review") or {}
    pipeline = repo.get_artifact(run_id, "pipeline") or {}
    score = review.get("reviewed_score", (pipeline.get("scores") or {}).get("reviewed_score"))
    verdict = review.get("classification", pipeline.get("classification"))
    return score, verdict


def default_push_crm(run_id: str, org_name: str, repo) -> dict:
    from zoho_crm import push_lead_to_zoho

    score, verdict = _score_and_verdict(repo, run_id)
    report = dict(repo.get_artifact(run_id, "report") or {})
    pipeline = repo.get_artifact(run_id, "pipeline") or {}
    report.setdefault(
        "reviewed_dimensions", (pipeline.get("scores") or {}).get("reviewed_dimensions", [])
    )
    return push_lead_to_zoho(
        org_name=org_name,
        report=SimpleNamespace(**report),
        score=score,
        classification=verdict or "",
        run_id=run_id,
    )


# ── workflow ────────────────────────────────────────────────────────────────
class Workflow:
    def __init__(
        self,
        repo,
        checkpointer,
        analyse: Callable[..., Any] = default_analyse,
        push_crm: Callable[..., dict] = default_push_crm,
    ):
        self.repo = repo
        self._analyse = analyse
        self._push_crm = push_crm
        g = StateGraph(RunState)
        g.add_node("analyse", self._node_analyse)
        g.add_node("approval", self._node_approval)
        g.add_node("crm_push", self._node_crm_push)
        g.add_node("rejected", self._node_rejected)
        g.add_edge(START, "analyse")
        g.add_conditional_edges(
            "analyse", lambda s: "approval" if s.get("status") == AWAITING else END
        )
        g.add_conditional_edges(
            "approval",
            lambda s: "crm_push" if s["decision"]["decision"] == "approve" else "rejected",
        )
        g.add_edge("crm_push", END)
        g.add_edge("rejected", END)
        self.graph = g.compile(checkpointer=checkpointer)

    @staticmethod
    def _config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}}

    # nodes
    def _node_analyse(self, state: RunState) -> dict:
        run_id = state["run_id"]
        try:
            self._analyse(state["org_name"], state.get("principal_name", ""), run_id, self.repo)
        except Exception as e:  # main.main records its own failures; this is a backstop
            logger.exception("analysis crashed for run %s", run_id)
            self.repo.fail_run(run_id, f"Analysis failed: {type(e).__name__}", stage="failed")
        run = self.repo.get_run(run_id) or {}
        return {"status": run.get("status", "failed")}

    def _node_approval(self, state: RunState) -> dict:
        decision = interrupt({"run_id": state["run_id"], "awaiting": "approval"})
        return {"decision": decision}

    def _set_crm_status(self, run_id: str, crm: dict) -> None:
        pipeline = self.repo.get_artifact(run_id, "pipeline")
        if not isinstance(pipeline, dict):
            return
        pipeline["crm"] = {**(pipeline.get("crm") or {}), **crm}
        self.repo.save_artifact(run_id, "pipeline", pipeline)

    def _node_crm_push(self, state: RunState) -> dict:
        run_id = state["run_id"]
        try:
            result = self._push_crm(run_id, state["org_name"], self.repo)
        except Exception as e:
            logger.exception("CRM push crashed for run %s", run_id)
            result = {"status": "failed", "error": f"{type(e).__name__}: {e}"}
        result = dict(result or {"status": "failed", "error": "No result from the CRM."})
        ok = result.get("status") == "success"
        self.repo.save_artifact(run_id, "zoho", result)
        self._set_crm_status(
            run_id,
            {
                "status": result.get("status"),
                "lead_id": result.get("zoho_lead_id"),
                "error": result.get("error"),
                "ui_message": (
                    "Lead created in Zoho CRM after approval."
                    if ok
                    else f"CRM push failed: {result.get('error', 'unknown error')}"
                ),
            },
        )
        self.repo.add_audit(
            run_id,
            "crm_push",
            state["decision"].get("actor", ""),
            {
                "status": result.get("status"),
                "lead_id": result.get("zoho_lead_id"),
                "error": result.get("error"),
            },
        )
        self.repo.update_run(run_id, status="completed", current_stage="complete")
        return {"status": "completed", "crm": result}

    def _node_rejected(self, state: RunState) -> dict:
        run_id = state["run_id"]
        self._set_crm_status(
            run_id, {"status": "rejected", "ui_message": "Rejected by a reviewer: no CRM push."}
        )
        self.repo.update_run(run_id, status="rejected", current_stage="rejected")
        return {"status": "rejected", "crm": {"status": "rejected"}}

    # public API
    def start(self, run_id: str, org_name: str, principal_name: str = "") -> str:
        """Run the analysis; returns the run's status (awaiting_approval or failed)."""
        self.graph.invoke(
            {"run_id": run_id, "org_name": org_name, "principal_name": principal_name},
            self._config(run_id),
        )
        return (self.repo.get_run(run_id) or {}).get("status", "failed")

    def is_waiting(self, run_id: str) -> bool:
        snapshot = self.graph.get_state(self._config(run_id))
        return "approval" in (snapshot.next or ())

    def decide(self, run_id: str, decision: str, actor: str, reason: str = "") -> dict:
        decision = (decision or "").strip().lower()
        actor = (actor or "").strip()
        reason = (reason or "").strip()
        if decision not in DECISIONS:
            raise DecisionRefused("Decision must be 'approve' or 'reject'.")
        if not actor or len(actor) > MAX_ACTOR_LEN:
            raise DecisionRefused(f"Say who decides (1 to {MAX_ACTOR_LEN} characters).")
        if decision == "reject" and not reason:
            raise DecisionRefused("A rejection needs a reason.")

        run = self.repo.get_run(run_id)
        if run is None:
            raise RunNotFound("Run not found.")
        if run["status"] != AWAITING or self.repo.get_decision(run_id) is not None:
            raise DecisionConflict("This run is not awaiting approval.")
        if not self.is_waiting(run_id):
            raise DecisionConflict(
                "This run is not awaiting approval: its workflow checkpoint is missing."
            )

        score, verdict = _score_and_verdict(self.repo, run_id)
        if not self.repo.record_decision(run_id, decision, actor, reason, score, verdict):
            raise DecisionConflict("This run is not awaiting approval: it was already decided.")
        self.repo.add_audit(
            run_id,
            "approved" if decision == "approve" else "rejected",
            actor,
            {"reason": reason, "score": score, "verdict": verdict},
        )
        payload = {"decision": decision, "actor": actor, "reason": reason}
        final = self.graph.invoke(Command(resume=payload), self._config(run_id))
        return {
            "run_id": run_id,
            "decision": decision,
            "status": final.get("status"),
            "crm": final.get("crm") or {},
        }


_workflows: dict[str, Workflow] = {}


def get_workflow(repo=None, url: str | None = None) -> Workflow:
    """The process-wide workflow for a database URL (default nodes)."""
    from edge.db import database_url
    from edge.repository import get_repository

    url = url or database_url()
    with _lock:
        wf = _workflows.get(url)
    if wf is None:
        wf = Workflow(repo or get_repository(url), make_checkpointer(url))
        with _lock:
            wf = _workflows.setdefault(url, wf)
    return wf
