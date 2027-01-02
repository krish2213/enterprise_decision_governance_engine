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
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from edge.endings import end_failed
from edge.stop import RunStopped

logger = logging.getLogger(__name__)

AWAITING = "awaiting_approval"
APPROVED = "approved"  # approved; waiting for the Zoho login or a retry
NOT_SENT = "skipped"  # CRM status: finished without sending (owner, 2026-12-27)
DECISIONS = ("approve", "reject")
MAX_ACTOR_LEN = 100
MAX_REASON_LEN = 2000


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
    """What the decision record stores: the outcome (no score) for runs after decision
    0012; the reviewed score and classification for runs scored with rubric v1."""
    outcome = repo.get_artifact(run_id, "outcome")
    if outcome:
        return None, outcome.get("outcome")
    review = repo.get_artifact(run_id, "review") or {}
    pipeline = repo.get_artifact(run_id, "pipeline") or {}
    score = review.get("reviewed_score", (pipeline.get("scores") or {}).get("reviewed_score"))
    verdict = review.get("classification", pipeline.get("classification"))
    return score, verdict


def build_lead(repo, run_id: str, org_name: str):
    """The CRM lead for a run, from its stored outcome (or rubric-v1 review), report and
    pipeline."""
    from edge import result_view
    from edge.crm import Lead, build_description, build_v1_description

    report = repo.get_artifact(run_id, "report") or {}
    pipeline = repo.get_artifact(run_id, "pipeline") or {}
    suitability = report.get("suitability_statement", "")
    positioning = report.get("positioning_note", "")
    outcome = repo.get_artifact(run_id, "outcome")
    if outcome:
        # The cross-check status from the run; never reported as passed when it did not run.
        check = pipeline.get("check_status") or "Not cross-checked"
        override = repo.get_artifact(run_id, "override")
        run = repo.get_run(run_id) or {}
        decision = repo.get_decision(run_id)
        description = build_description(
            outcome,
            check,
            org=org_name,
            principal=run.get("principal_name") or "",
            run_id=run_id,
            matrix=repo.get_artifact(run_id, "need_matrix"),
            cross_check=repo.get_artifact(run_id, "cross_check"),
            questions=result_view.first_call(repo, run) if run else None,
            decision=decision,
            override=override,
        )
        final = (override or {}).get("outcome") or outcome.get("outcome") or ""
        return Lead(org_name, run_id, final, check, description)
    score, verdict = _score_and_verdict(repo, run_id)
    dims = (pipeline.get("scores") or {}).get("reviewed_dimensions", [])
    description = build_v1_description(score, verdict or "", dims, suitability, positioning)
    return Lead(org_name, run_id, verdict or "", "Not cross-checked", description, score=score)


def _without_tokens(result: dict) -> dict:
    """Defence in depth: no token-like key ever reaches the checkpoint or database."""
    return {
        k: v for k, v in (result or {}).items() if "token" not in k.lower() or k == "token_revoked"
    }


# ── workflow ────────────────────────────────────────────────────────────────
class Workflow:
    """analyse -> approval -> crm | rejected.

    The `crm` step depends on the mode: with `crm_login` (EDGE_CRM_MODE=zoho) it waits
    for the approver's Zoho login (a second interrupt), and a failed push waits again
    so it can be retried; with `push_crm` (tests) it pushes at once; otherwise
    (EDGE_CRM_MODE=off) it records that no push was made.
    """

    def __init__(
        self,
        repo,
        checkpointer,
        analyse: Callable[..., Any] = default_analyse,
        push_crm: Callable[..., dict] | None = None,
        crm_login: bool = False,
    ):
        self.repo = repo
        self._analyse = analyse
        self._push_crm = push_crm
        self.crm_login = crm_login
        g = StateGraph(RunState)
        g.add_node("analyse", self._node_analyse)
        g.add_node("approval", self._node_approval)
        g.add_node("crm", self._node_crm)
        g.add_node("rejected", self._node_rejected)
        g.add_edge(START, "analyse")
        g.add_conditional_edges(
            "analyse", lambda s: "approval" if s.get("status") == AWAITING else END
        )
        g.add_conditional_edges(
            "approval",
            lambda s: "crm" if s["decision"]["decision"] == "approve" else "rejected",
        )
        # Back to the sign-in wait while the run is still approved (a failed push can be
        # retried); a sent lead, "finished without sending" or no CRM ends it.
        g.add_conditional_edges(
            "crm",
            lambda s: (
                "crm" if (self.repo.get_run(s["run_id"]) or {}).get("status") == APPROVED else END
            ),
        )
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
        except RunStopped:
            self.repo.end_run(run_id, "stopped")
        except Exception as e:  # main.main records its own failures; this is a backstop
            logger.exception("analysis crashed for run %s", run_id)
            end_failed(self.repo, run_id, e, "analysis")
        if self.repo.is_active(run_id):
            error = RuntimeError("The analysis returned without ending the run.")
            end_failed(self.repo, run_id, error, "analysis")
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

    def _wait_for_login(self, state: RunState) -> dict:
        run_id = state["run_id"]
        previous = state.get("crm") or {}
        if previous.get("status") == "failed":
            status = "failed"
            message = (
                f"CRM push failed: {previous.get('error', 'unknown error')}. "
                "Connect Zoho CRM again to retry."
            )
        else:
            status = "awaiting_crm_login"
            message = "Approved. Connect Zoho CRM (India) to push the lead."
        self._set_crm_status(run_id, {"status": status, "ui_message": message})
        self.repo.update_run(run_id, status=APPROVED, current_stage="awaiting_crm_login")
        return interrupt({"run_id": run_id, "awaiting": "crm_login"})

    def _was_waiting(self, run_id: str) -> bool:
        """This run already paused for a Zoho sign-in (so a resume carries a result), even
        if Zoho sending has been switched off since."""
        crm = (self.repo.get_artifact(run_id, "pipeline") or {}).get("crm") or {}
        run = self.repo.get_run(run_id) or {}
        return run.get("status") == APPROVED and crm.get("status") in (
            "awaiting_crm_login",
            "failed",
        )

    def _node_crm(self, state: RunState) -> dict:
        run_id = state["run_id"]
        typed_actor = state["decision"].get("actor", "")
        waited = self.crm_login or self._was_waiting(run_id)
        if waited:
            result = self._wait_for_login(state)
        elif self._push_crm is not None:
            try:
                result = self._push_crm(run_id, state["org_name"], self.repo)
            except Exception as e:
                logger.exception("CRM push crashed for run %s", run_id)
                result = {"status": "failed", "error": f"{type(e).__name__}: {e}"}
        else:
            result = {"status": "off"}
        result = _without_tokens(
            dict(result or {"status": "failed", "error": "No result from the CRM."})
        )

        if result.get("status") == NOT_SENT:
            # "Finished without sending", chosen by a person (owner, 2026-12-27).
            actor = result.get("actor") or typed_actor
            self._set_crm_status(
                run_id,
                {"status": NOT_SENT, "error": None,
                 "ui_message": "Approved. Finished without sending to Zoho CRM."},
            )  # fmt: skip
            self.repo.add_audit(run_id, "crm_not_sent", actor, {"reason": result.get("reason")})
            self.repo.update_run(run_id, status="completed", current_stage="complete")
            return {"status": "completed", "crm": {"status": NOT_SENT}}

        if result.get("status") == "off":
            self._set_crm_status(
                run_id,
                {
                    "status": "off",
                    "ui_message": "Approved. CRM push is turned off (EDGE_CRM_MODE=off).",
                },
            )
            self.repo.add_audit(run_id, "crm_skipped", typed_actor, {"reason": "crm_mode_off"})
            self.repo.update_run(run_id, status="completed", current_stage="complete")
            return {"status": "completed", "crm": result}

        ok = result.get("status") == "success"
        approver = result.get("approver") or {}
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
            approver.get("email") or typed_actor,
            {
                "status": result.get("status"),
                "lead_id": result.get("zoho_lead_id"),
                "error": result.get("error"),
                # The Zoho account that logged in is the verified approver; the typed
                # name on the decision is self-declared.
                "zoho_user": approver or None,
                "self_declared_actor": typed_actor,
                "token_revoked": result.get("token_revoked"),
            },
        )
        if waited and not ok:
            return {"crm": result}  # back to the login wait: the push can be retried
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
        """Run the analysis; returns the run's status (awaiting_approval, failed or stopped)."""
        self.graph.invoke(
            {"run_id": run_id, "org_name": org_name, "principal_name": principal_name},
            self._config(run_id),
        )
        return (self.repo.get_run(run_id) or {}).get("status", "failed")

    def _next(self, run_id: str) -> tuple:
        return tuple(self.graph.get_state(self._config(run_id)).next or ())

    def is_waiting(self, run_id: str) -> bool:
        return "approval" in self._next(run_id)

    def waiting_for_crm(self, run_id: str) -> bool:
        run = self.repo.get_run(run_id) or {}
        return run.get("status") == APPROVED and "crm" in self._next(run_id)

    def finish_without_sending(self, run_id: str, actor: str, reason: str = "") -> dict:
        """End an approved run that is waiting for its Zoho sign-in, without sending."""
        actor, reason = (actor or "").strip(), (reason or "").strip()
        if not actor or len(actor) > MAX_ACTOR_LEN:
            raise DecisionRefused(f"Say who decides (1 to {MAX_ACTOR_LEN} characters).")
        if len(reason) > MAX_REASON_LEN:
            raise DecisionRefused(f"The reason must be at most {MAX_REASON_LEN} characters.")
        return self.complete_crm(run_id, {"status": NOT_SENT, "actor": actor, "reason": reason})

    def complete_crm(self, run_id: str, result: dict) -> dict:
        """Resume a run waiting for its Zoho login with the push result (no token)."""
        if self.repo.get_run(run_id) is None:
            raise RunNotFound("Run not found.")
        if not self.waiting_for_crm(run_id):
            raise DecisionConflict("This run is not waiting for a Zoho login.")
        final = self.graph.invoke(Command(resume=_without_tokens(result)), self._config(run_id))
        return {
            "run_id": run_id,
            "status": (self.repo.get_run(run_id) or {}).get("status"),
            "crm": final.get("crm") or {},
        }

    def decide(
        self,
        run_id: str,
        decision: str,
        actor: str,
        reason: str = "",
        override_outcome: str | None = None,
        override_reason: str = "",
    ) -> dict:
        """Record the run's one decision and resume it. An approval may override the
        outcome (decision 0012): a different outcome and a required reason, stored beside
        the original; the final outcome is what the CRM receives."""
        decision = (decision or "").strip().lower()
        actor = (actor or "").strip()
        reason = (reason or "").strip()
        override_outcome = (override_outcome or "").strip() or None
        override_reason = (override_reason or "").strip()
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
        override = self._override(run_id, decision, verdict, override_outcome, override_reason)
        check = (self.repo.get_artifact(run_id, "pipeline") or {}).get("check_status")
        final = override["outcome"] if override else verdict
        if not self.repo.record_decision(run_id, decision, actor, reason, score, final):
            raise DecisionConflict("This run is not awaiting approval: it was already decided.")
        detail = {"reason": reason, "score": score, "verdict": final, "check_status": check}
        if override:
            override |= {"actor": actor, "check_status": check}
            self.repo.save_artifact(run_id, "override", override)
            detail["override"] = {k: override[k] for k in ("original", "outcome", "reason")}
        self.repo.add_audit(
            run_id, "approved" if decision == "approve" else "rejected", actor, detail
        )
        payload = {"decision": decision, "actor": actor, "reason": reason}
        final = self.graph.invoke(Command(resume=payload), self._config(run_id))
        crm = final.get("crm") or {}
        if self.waiting_for_crm(run_id):
            crm = {"status": "awaiting_crm_login"}
        return {
            "run_id": run_id,
            "decision": decision,
            "status": (self.repo.get_run(run_id) or {}).get("status"),
            "crm": crm,
        }

    def _override(self, run_id, decision, verdict, to, reason) -> dict | None:
        """The checked override, or None when the approver keeps the outcome."""
        from edge.outcome import OUTCOMES

        if to is None:
            if reason:
                raise DecisionRefused("An override reason needs an override outcome.")
            return None
        if decision != "approve":
            raise DecisionRefused("Only an approval can override the outcome.")
        if self.repo.get_artifact(run_id, "outcome") is None:
            raise DecisionRefused("Runs scored with rubric v1 have no outcome to override.")
        if to not in OUTCOMES:
            raise DecisionRefused(f"The override must be one of: {', '.join(OUTCOMES)}.")
        if to == verdict:
            raise DecisionRefused("The override is the same as the outcome.")
        if not reason or len(reason) > MAX_REASON_LEN:
            raise DecisionRefused(f"An override needs a reason (1 to {MAX_REASON_LEN} characters).")
        return {"original": verdict, "outcome": to, "reason": reason}


_workflows: dict[str, Workflow] = {}


def get_workflow(repo=None, url: str | None = None) -> Workflow:
    """The process-wide workflow for a database URL (default nodes)."""
    from edge.db import database_url
    from edge.repository import get_repository

    url = url or database_url()
    with _lock:
        wf = _workflows.get(url)
    if wf is None:
        from edge.crm import crm_mode

        wf = Workflow(
            repo or get_repository(url),
            make_checkpointer(url),
            crm_login=crm_mode() == "zoho",
        )
        with _lock:
            wf = _workflows.setdefault(url, wf)
    return wf
