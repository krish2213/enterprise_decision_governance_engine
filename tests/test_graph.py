"""LangGraph workflow: analyse (all 7 agents) -> approval interrupt -> CRM push.

The analysis and the CRM push are injected fakes; the graph, its checkpoints and the
decision records are real (SQLite)."""

import pytest

from edge import graph


@pytest.fixture(autouse=True)
def _close_checkpointers():
    yield
    graph.reset_checkpointers()


class Fakes:
    def __init__(self, repo, outcome="awaiting_approval", recommends="Pursue"):
        """`recommends`: edge's outcome, or None for a run scored with rubric v1."""
        self.repo, self.outcome, self.pushed = repo, outcome, []
        self.recommends = recommends

    def analyse(self, org_name, principal_name, run_id, repo):
        if self.outcome == "failed":
            repo.end_run(run_id, "failed", fail_reason="unknown")
            return
        repo.save_artifact(
            run_id,
            "pipeline",
            {
                "scores": {"reviewed_score": 0.76},
                "verdict": {},
                "crm": {"status": "awaiting_approval"},
            },
        )
        if self.recommends:
            repo.save_artifact(run_id, "outcome", {"outcome": self.recommends, "rule": 6})
        repo.save_artifact(run_id, "review", {"reviewed_score": 0.76, "classification": "proceed"})
        repo.save_artifact(run_id, "report", {"suitability_statement": "Good fit."})
        repo.update_run(run_id, status="awaiting_approval", current_stage="awaiting_approval")

    def crm(self, run_id, org_name, repo):
        self.pushed.append(run_id)
        return {"status": "success", "zoho_lead_id": "L-1"}


def _workflow(repo, db_url, fakes):
    return graph.Workflow(
        repo, graph.make_checkpointer(db_url), analyse=fakes.analyse, push_crm=fakes.crm
    )


def test_run_pauses_for_approval(repo, db_url):
    f = Fakes(repo)
    run_id = repo.create_run("Acme")
    _workflow(repo, db_url, f).start(run_id, "Acme", "Principal")
    assert repo.get_run(run_id)["status"] == "awaiting_approval"
    assert f.pushed == []
    assert repo.get_decision(run_id) is None


def test_approval_after_a_restart_resumes_and_pushes_once(repo, db_url):
    f = Fakes(repo)
    run_id = repo.create_run("Acme")
    _workflow(repo, db_url, f).start(run_id, "Acme", "Principal")

    # A new process: a fresh workflow and checkpointer on the same database.
    graph.reset_checkpointers()
    result = _workflow(repo, db_url, f).decide(run_id, "approve", "owner", "Strong fit")
    assert f.pushed == [run_id]
    assert result["crm"]["status"] == "success"
    run = repo.get_run(run_id)
    assert run["status"] == "completed"
    assert repo.get_artifact(run_id, "zoho")["zoho_lead_id"] == "L-1"
    assert repo.get_artifact(run_id, "pipeline")["crm"]["status"] == "success"
    d = repo.get_decision(run_id)
    assert (d["decision"], d["actor"], d["reason"]) == ("approve", "owner", "Strong fit")
    assert d["score"] is None and d["verdict"] == "Pursue"
    events = [a["event"] for a in repo.list_audit(run_id)]
    assert events == ["approved", "crm_push"]


def test_reject_ends_the_run_without_a_push(repo, db_url):
    f = Fakes(repo)
    run_id = repo.create_run("Acme")
    w = _workflow(repo, db_url, f)
    w.start(run_id, "Acme", "")
    w.decide(run_id, "reject", "owner", "Too small")
    assert f.pushed == []
    assert repo.get_run(run_id)["status"] == "rejected"
    assert repo.get_artifact(run_id, "pipeline")["crm"]["status"] == "rejected"
    assert [a["event"] for a in repo.list_audit(run_id)] == ["rejected"]


def test_a_failed_analysis_never_reaches_approval(repo, db_url):
    f = Fakes(repo, outcome="failed")
    run_id = repo.create_run("Acme")
    w = _workflow(repo, db_url, f)
    w.start(run_id, "Acme", "")
    assert repo.get_run(run_id)["status"] == "failed"
    with pytest.raises(graph.DecisionRefused, match="not awaiting approval"):
        w.decide(run_id, "approve", "owner", "")


def test_a_run_is_decided_only_once(repo, db_url):
    f = Fakes(repo)
    run_id = repo.create_run("Acme")
    w = _workflow(repo, db_url, f)
    w.start(run_id, "Acme", "")
    w.decide(run_id, "approve", "owner", "")
    with pytest.raises(graph.DecisionRefused):
        w.decide(run_id, "reject", "someone", "changed my mind")
    assert f.pushed == [run_id]


@pytest.mark.parametrize(
    "decision,actor,reason",
    [
        ("maybe", "owner", "x"),
        ("approve", "", "x"),
        ("reject", "owner", ""),
        ("approve", "o" * 101, ""),
    ],
)
def test_bad_decisions_are_refused(repo, db_url, decision, actor, reason):
    f = Fakes(repo)
    run_id = repo.create_run("Acme")
    w = _workflow(repo, db_url, f)
    w.start(run_id, "Acme", "")
    with pytest.raises(graph.DecisionRefused):
        w.decide(run_id, decision, actor, reason)
    assert repo.get_run(run_id)["status"] == "awaiting_approval"


def test_failed_crm_push_is_recorded_not_hidden(repo, db_url):
    f = Fakes(repo)
    f.crm = lambda run_id, org_name, repo: {"status": "failed", "error": "Zoho said no"}
    run_id = repo.create_run("Acme")
    w = _workflow(repo, db_url, f)
    w.start(run_id, "Acme", "")
    w.decide(run_id, "approve", "owner", "")
    run = repo.get_run(run_id)
    assert run["status"] == "completed"  # the decision stands; the push result is shown
    assert repo.get_artifact(run_id, "pipeline")["crm"]["status"] == "failed"
    audit = repo.list_audit(run_id)
    assert audit[-1]["event"] == "crm_push" and audit[-1]["detail"]["status"] == "failed"


# ── EDGE_CRM_MODE=zoho: approval waits for the approver's Zoho login ───────────
def _login_workflow(repo, db_url, fakes):
    return graph.Workflow(
        repo, graph.make_checkpointer(db_url), analyse=fakes.analyse, crm_login=True
    )


PUSHED = {
    "status": "success",
    "zoho_lead_id": "Z-9",
    "approver": {"email": "owner@example.com", "name": "Owner"},
    "token_revoked": True,
}


def test_approve_waits_for_zoho_login_then_records_the_push(repo, db_url):
    f = Fakes(repo)
    run_id = repo.create_run("Acme")
    w = _login_workflow(repo, db_url, f)
    w.start(run_id, "Acme", "")
    out = w.decide(run_id, "approve", "typed name", "fit")
    assert out["crm"]["status"] == "awaiting_crm_login"
    assert repo.get_run(run_id)["status"] == "approved"
    assert repo.get_artifact(run_id, "pipeline")["crm"]["status"] == "awaiting_crm_login"
    assert w.waiting_for_crm(run_id)

    graph.reset_checkpointers()  # the login may finish after a restart
    w = _login_workflow(repo, db_url, f)
    done = w.complete_crm(run_id, PUSHED)
    assert done["status"] == "completed" and done["crm"]["zoho_lead_id"] == "Z-9"
    push = repo.list_audit(run_id)[-1]
    assert push["event"] == "crm_push" and push["actor"] == "owner@example.com"
    assert push["detail"]["zoho_user"]["email"] == "owner@example.com"
    assert push["detail"]["self_declared_actor"] == "typed name"
    assert push["detail"]["token_revoked"] is True
    with pytest.raises(graph.DecisionConflict):
        w.complete_crm(run_id, PUSHED)


def test_failed_push_after_login_can_be_retried(repo, db_url):
    f = Fakes(repo)
    run_id = repo.create_run("Acme")
    w = _login_workflow(repo, db_url, f)
    w.start(run_id, "Acme", "")
    w.decide(run_id, "approve", "owner", "")
    w.complete_crm(run_id, {"status": "failed", "error": "Zoho said no"})
    assert repo.get_run(run_id)["status"] == "approved" and w.waiting_for_crm(run_id)
    crm = repo.get_artifact(run_id, "pipeline")["crm"]
    assert crm["status"] == "failed" and "retry" in crm["ui_message"]
    w.complete_crm(run_id, PUSHED)
    assert repo.get_run(run_id)["status"] == "completed"
    events = [a["event"] for a in repo.list_audit(run_id)]
    assert events == ["approved", "crm_push", "crm_push"]


def test_no_token_reaches_the_database_or_checkpoint(repo, db_url):
    if not db_url.startswith("sqlite"):
        pytest.skip("reads the SQLite file directly")
    f = Fakes(repo)
    run_id = repo.create_run("Acme")
    w = _login_workflow(repo, db_url, f)
    w.start(run_id, "Acme", "")
    w.decide(run_id, "approve", "owner", "")
    w.complete_crm(run_id, {**PUSHED, "access_token": "SECRET-TOKEN-123"})
    graph.reset_checkpointers()
    repo.engine.dispose()
    path = db_url.replace("sqlite:///", "")
    blob = b""
    for suffix in ("", "-wal"):
        try:
            with open(path + suffix, "rb") as fh:
                blob += fh.read()
        except FileNotFoundError:
            pass
    assert b"SECRET-TOKEN-123" not in blob


def test_crm_off_records_the_approval_without_a_push(repo, db_url):
    f = Fakes(repo)
    run_id = repo.create_run("Acme")
    w = graph.Workflow(repo, graph.make_checkpointer(db_url), analyse=f.analyse)
    w.start(run_id, "Acme", "")
    out = w.decide(run_id, "approve", "owner", "")
    assert out["status"] == "completed" and out["crm"]["status"] == "off"
    assert repo.get_artifact(run_id, "pipeline")["crm"]["status"] == "off"
    assert repo.get_artifact(run_id, "zoho") is None
    assert [a["event"] for a in repo.list_audit(run_id)] == ["approved", "crm_skipped"]


def test_an_outcome_run_records_the_outcome_and_no_score(repo, db_url):
    f = Fakes(repo)
    run_id = repo.create_run("Acme")
    _workflow(repo, db_url, f).start(run_id, "Acme", "Principal")
    repo.save_artifact(
        run_id,
        "outcome",
        {"outcome": "Pursue", "rule": 6, "rule_text": "t", "reason": "r", "counts": {}},
    )
    _workflow(repo, db_url, f).decide(run_id, "approve", "owner", "ok")
    d = repo.get_decision(run_id)
    assert d["score"] is None and d["verdict"] == "Pursue"
    lead = graph.build_lead(repo, run_id, "Acme")
    assert lead.outcome == "Pursue" and lead.score is None
    assert lead.check_status == "Not cross-checked"
    assert lead.description.startswith("Outcome: Pursue\n") and run_id not in lead.description


# ── override (decision 0012, E3) ─────────────────────────────────────────────


def _outcome_run(repo, db_url, f, outcome="Qualify Further"):
    run_id = repo.create_run("Acme")
    w = _workflow(repo, db_url, f)
    w.start(run_id, "Acme", "P")
    repo.save_artifact(
        run_id, "outcome", {"outcome": outcome, "rule": 4, "rule_text": "r", "reason": "why"}
    )
    pipeline = repo.get_artifact(run_id, "pipeline")
    repo.save_artifact(run_id, "pipeline", pipeline | {"check_status": "Cross-checked"})
    return w, run_id


def test_approve_with_an_override_stores_both_outcomes_and_pushes_the_new_one(repo, db_url):
    f = Fakes(repo)
    w, run_id = _outcome_run(repo, db_url, f)
    w.decide(run_id, "approve", "owner", "ok", "Pursue", "Budget confirmed on a call")
    o = repo.get_artifact(run_id, "override")
    assert o == {
        "original": "Qualify Further",
        "outcome": "Pursue",
        "reason": "Budget confirmed on a call",
        "actor": "owner",
        "check_status": "Cross-checked",
    }
    assert repo.get_artifact(run_id, "outcome")["outcome"] == "Qualify Further"  # kept
    assert repo.get_decision(run_id)["verdict"] == "Pursue"
    approved = repo.list_audit(run_id)[0]
    assert approved["detail"]["check_status"] == "Cross-checked"
    assert approved["detail"]["override"] == {
        "original": "Qualify Further",
        "outcome": "Pursue",
        "reason": "Budget confirmed on a call",
    }
    lead = graph.build_lead(repo, run_id, "Acme")
    assert lead.outcome == "Pursue"
    assert lead.description.startswith("Outcome: Pursue\n\nReason: Budget confirmed on a call\n\n")
    assert "Approved by: owner" in lead.description


def test_approve_without_override_records_the_check_status(repo, db_url):
    f = Fakes(repo)
    w, run_id = _outcome_run(repo, db_url, f)
    w.decide(run_id, "approve", "owner")
    assert repo.get_artifact(run_id, "override") is None
    assert repo.get_decision(run_id)["verdict"] == "Qualify Further"
    assert repo.list_audit(run_id)[0]["detail"]["check_status"] == "Cross-checked"
    assert graph.build_lead(repo, run_id, "Acme").outcome == "Qualify Further"


@pytest.mark.parametrize(
    "decision,to,why,message",
    [
        ("approve", "Pursue", "", "needs a reason"),
        ("approve", "Great", "r", "must be one of"),
        ("approve", "Qualify Further", "r", "same as the outcome"),
        ("reject", "Pursue", "r", "Only an approval"),
        ("approve", None, "r", "needs an override outcome"),
        ("approve", "Pursue", "x" * 401, "at most 400 characters"),
    ],
)
def test_bad_overrides_are_refused_and_leave_the_run_waiting(
    repo, db_url, decision, to, why, message
):
    f = Fakes(repo)
    w, run_id = _outcome_run(repo, db_url, f)
    with pytest.raises(graph.DecisionRefused, match=message):
        w.decide(run_id, decision, "owner", "reason", to, why)
    assert repo.get_decision(run_id) is None and repo.list_audit(run_id) == []
    assert repo.get_run(run_id)["status"] == "awaiting_approval"


def test_rubric_v1_runs_cannot_be_overridden(repo, db_url):
    f = Fakes(repo, recommends=None)
    run_id = repo.create_run("Acme")
    w = _workflow(repo, db_url, f)
    w.start(run_id, "Acme", "P")
    with pytest.raises(graph.DecisionRefused, match="rubric v1"):
        w.decide(run_id, "approve", "owner", "", "Pursue", "r")
