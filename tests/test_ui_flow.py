"""The flow for the new UI (owner, 2026-12-27): seller documents replaced as one set,
"finish without sending", the Zoho return address, live agent times and safe events,
research in the runs list, the final result, audit events with their source, agent
results, reasons to go ahead or hold back, and the Zoho lead preview. Fakes only."""

import io
from datetime import timedelta

import pytest

from edge import crm, graph
from tests.test_api_crm import _callback, _state
from tests.test_api_crm import setup as crm_setup  # noqa: F401
from tests.test_api_public import CODE, H, client  # noqa: F401
from tests.test_crm import ENV, FakeHttp
from tests.test_graph import Fakes
from tests.test_pipeline_offline import pipeline, with_need  # noqa: F401
from tests.test_ui_data import CC, T0, at


@pytest.fixture
def embedder():
    from edge.embeddings import set_embedder
    from tests.fakes import KeywordEmbeddings

    set_embedder(KeywordEmbeddings())
    yield
    set_embedder(None)


def _put_docs(client, *files):  # noqa: F811
    data = {"files": [(io.BytesIO(body), name) for name, body in files]}
    return client.put("/api/principal/documents", data=data,
                      content_type="multipart/form-data", headers=H)  # fmt: skip


def _names(client):  # noqa: F811
    docs = client.get("/api/principal/documents", headers=H).get_json()["documents"]
    return [d["filename"] for d in docs]


# ── 1. seller documents ──


def test_seller_documents_are_listed_and_replaced_as_one_set(client, repo, embedder):  # noqa: F811
    r = _put_docs(client, ("a.txt", b"We forecast demand."), ("b.txt", b"We cut waste."))
    assert r.status_code == 200 and [f["filename"] for f in r.get_json()["files"]] == [
        "a.txt",
        "b.txt",
    ]
    assert _names(client) == ["a.txt", "b.txt"]
    r = _put_docs(client, ("c.txt", b"We ship nationwide."))
    assert r.get_json()["replaced_chunks"] == 2
    assert _names(client) == ["c.txt"]  # never old and new together


def test_a_bad_file_replaces_nothing(client, repo, embedder):  # noqa: F811
    _put_docs(client, ("a.txt", b"We forecast demand."))
    r = _put_docs(client, ("b.txt", b"Fine text."), ("blank.txt", b"   \n "))
    assert r.status_code == 400 and "no readable text" in r.get_json()["error"]
    assert _names(client) == ["a.txt"]


def test_seller_documents_cannot_change_while_a_run_is_active(client, repo, embedder):  # noqa: F811
    _put_docs(client, ("a.txt", b"We forecast demand."))
    run_id = repo.create_run("Acme")
    repo.update_run(run_id, status="running")
    assert _put_docs(client, ("b.txt", b"New text.")).status_code == 409
    old = client.post("/api/upload/principal", headers=H, content_type="multipart/form-data",
                      data={"file": (io.BytesIO(b"New text."), "b.txt")})  # fmt: skip
    assert old.status_code == 409
    assert _names(client) == ["a.txt"]


def test_past_runs_keep_the_seller_text_they_read(client, repo, embedder):  # noqa: F811
    run_id = repo.create_run("Acme")
    repo.add_source(run_id, "principal_doc:1", "principal_doc", "We forecast demand.")
    _put_docs(client, ("c.txt", b"Something else entirely."))
    assert repo.list_sources(run_id) == {"principal_doc:1": "We forecast demand."}


def test_seller_documents_need_the_code(client):  # noqa: F811
    assert client.get("/api/principal/documents").status_code == 401
    assert client.put("/api/principal/documents").status_code == 401


# ── 2 and 3. finish without sending, and where Zoho returns the browser ──


def _approve(web, run_id, **extra):
    return web.post(f"/api/runs/{run_id}/approve", json={"actor": "Priya", **extra}).get_json()


def test_finish_without_sending_ends_an_approved_run(crm_setup, repo):  # noqa: F811
    web, run_id, http = crm_setup
    url = _approve(web, run_id)["crm"]["authorize_url"]
    r = web.post(f"/api/runs/{run_id}/crm/skip", json={"actor": "Priya", "reason": "Later"})
    body = r.get_json()
    assert r.status_code == 200 and body["status"] == "completed"
    assert body["final"]["crm"]["result"] == "not_sent"
    assert body["final"]["crm"]["text"] == "Finished without sending."
    assert body["final"]["decision"]["actor"] == "Priya" and body["final"]["finished"]
    last = repo.list_audit(run_id)[-1]
    assert last["event"] == "crm_not_sent" and last["actor"] == "Priya"
    # The old sign-in link can no longer send it, and nothing reached Zoho.
    assert (
        _callback(web, _state(url)).headers["Location"]
        == f"/runs/{run_id}/decision?crm=not_waiting"
    )
    assert not http.urls("/Leads/upsert")
    assert web.post(f"/api/runs/{run_id}/crm/connect").status_code == 409
    assert web.post(f"/api/runs/{run_id}/crm/skip", json={"actor": "P"}).status_code == 409


def test_finish_without_sending_needs_a_name_and_an_approved_run(crm_setup):  # noqa: F811
    web, run_id, _ = crm_setup
    assert web.post(f"/api/runs/{run_id}/crm/skip", json={"actor": "P"}).status_code == 409
    _approve(web, run_id)
    assert web.post(f"/api/runs/{run_id}/crm/skip", json={}).status_code == 400
    assert web.post("/api/runs/nope/crm/skip", json={"actor": "P"}).status_code == 404


def test_finish_without_sending_never_runs_during_a_push(crm_setup):  # noqa: F811
    import api

    web, run_id, _ = crm_setup
    _approve(web, run_id)
    with api._crm_lock:  # a push holds it
        r = web.post(f"/api/runs/{run_id}/crm/skip", json={"actor": "P"})
    assert r.status_code == 409 and "in progress" in r.get_json()["error"]


def test_with_zoho_off_approval_already_finished_without_sending(repo, db_url, monkeypatch):
    import api

    wf = graph.Workflow(repo, graph.make_checkpointer(db_url), analyse=Fakes(repo).analyse)
    monkeypatch.setattr(api, "_workflow", lambda: wf)
    monkeypatch.setenv("EDGE_ACCESS_CODE", CODE)
    api.app.config["EDGE_REPO"] = repo
    try:
        run_id = repo.create_run("Acme")
        wf.start(run_id, "Acme", "P")
        c = api.app.test_client()
        c.post(f"/api/runs/{run_id}/approve", json={"actor": "Priya"}, headers=H)
        body = c.post(f"/api/runs/{run_id}/crm/skip", json={"actor": "Priya"}, headers=H).get_json()
        assert body["already_finished"] and body["status"] == "completed"
        assert body["final"]["crm"]["result"] == "not_sent"
    finally:
        api.app.config.pop("EDGE_REPO", None)
        graph.reset_checkpointers()


def test_a_run_left_waiting_when_zoho_is_switched_off_can_still_finish(
    crm_setup,  # noqa: F811
    repo,
    db_url,
    monkeypatch,
):
    import api

    web, run_id, _ = crm_setup
    _approve(web, run_id)
    off = graph.Workflow(repo, graph.make_checkpointer(db_url), analyse=Fakes(repo).analyse)
    monkeypatch.setattr(api, "_workflow", lambda: off)
    r = web.post(f"/api/runs/{run_id}/crm/skip", json={"actor": "Priya"})
    assert r.status_code == 200 and repo.get_run(run_id)["status"] == "completed"


def test_an_expired_sign_in_returns_to_its_run(crm_setup, repo, monkeypatch):  # noqa: F811
    import api

    web, run_id, http = crm_setup
    _approve(web, run_id)
    expired = repo.create_oauth_state(run_id, ttl_seconds=-1)
    r = _callback(web, expired)
    assert r.headers["Location"] == f"/runs/{run_id}/decision?crm=expired" and not http.calls
    # One constant decides the path: the run's Decide screen (owner, 2026-12-27).
    assert api.CRM_RETURN_PATH == "/runs/{run_id}/decision"
    monkeypatch.setattr(api, "CRM_RETURN_PATH", "/elsewhere/{run_id}")
    assert _callback(web, repo.create_oauth_state(run_id, -1)).headers["Location"] == (
        f"/elsewhere/{run_id}?crm=expired"
    )
    assert _callback(web, "never-issued").headers["Location"] == "/?crm=invalid_state"


# ── 4. agent times and safe live events ──

STEPS = [
    {"agent": "client_collector", "tool": "fetch_target_client_info", "kind": "tool_start",
     "detail": "Initiating", "timestamp": at(22)},
    {"agent": "client_collector", "tool": "fetch_target_client_info", "kind": "tool_end",
     "detail": "Completed — SECRET DOCUMENT TEXT", "timestamp": at(30)},
    {"agent": "researcher", "tool": "search", "kind": "research",
     "detail": "Step 1: search [N1] acme plans 2027", "timestamp": at(60)},
    {"agent": "researcher", "tool": "read_page", "kind": "research",
     "detail": "Step 2: read_page [N1] https://x.example (refused: read a search result first)",
     "timestamp": at(61)},
    {"agent": "auditor", "tool": "approver_note", "kind": "milestone",
     "detail": "PRIVATE NOTE about the web", "timestamp": at(80)},
]  # fmt: skip
TIMELINE = [
    {"stage": "Company Context Extraction — Started", "timestamp": at(1)},
    {"stage": "Company Context Extraction — Complete", "timestamp": at(21)},
    {"stage": "Review — Started", "timestamp": at(40)},
    {"stage": "Review — Complete", "timestamp": at(50)},
    {"stage": "Approver Note and Report — Started", "timestamp": at(70)},
    {"stage": "Approver Note and Report — Complete", "timestamp": at(90)},
]


def test_agent_times_come_from_their_stages():
    from edge.progress import agent_times, stages

    now = T0 + timedelta(seconds=100)
    times = {a["agent"]: a for a in agent_times(stages(TIMELINE, False, now), now)}
    assert times["company_analyst"]["started_at"] == at(1)
    assert times["company_analyst"]["ended_at"] == at(21)
    assert times["company_analyst"]["duration_seconds"] == 20.0
    assert times["advocate"]["shared_with"] == "skeptic"
    assert times["advocate"]["duration_seconds"] == times["skeptic"]["duration_seconds"] == 10.0
    # The Auditor and the Reporter run in one step: both get its whole time, shared; the
    # Auditor's note (at 80) is stored when the step ends and does not split it.
    for agent, other in (("auditor", "reporter"), ("reporter", "auditor")):
        assert times[agent]["shared_with"] == other
        assert (times[agent]["started_at"], times[agent]["ended_at"]) == (at(70), at(90))
        assert times[agent]["duration_seconds"] == 20.0
    assert times["researcher"]["started_at"] is None  # its stage never started


def test_live_events_are_safe_and_show_when_a_rule_stopped_the_researcher():
    from edge.progress import events

    out = events(TIMELINE, STEPS, None)
    text = str(out)
    assert "SECRET DOCUMENT TEXT" not in text and "PRIVATE NOTE" not in text
    assert {"at": at(30), "agent": "client_collector", "kind": "tool",
            "text": "Finished: web search"} in out  # fmt: skip
    stopped = [e for e in out if e["kind"] == "stopped"]
    assert len(stopped) == 1 and "refused: read a search result first" in stopped[0]["text"]
    # Once the research record is stored, its steps are used instead.
    research = {"status": "completed", "reason": "done", "steps": [
        {"n": 1, "action": "search", "item": "N1", "query": "q", "started_at": at(60),
         "check": {"answer": "confirmed", "reason": "PAGE TEXT"}},
    ]}  # fmt: skip
    out = events(TIMELINE, STEPS, research)
    assert "PAGE TEXT" not in str(out)
    assert [e["text"] for e in out if e["agent"] == "researcher"] == [
        "Step 1: search [N1] q (checked: confirmed)",
        "Research completed: done",
    ]


def test_progress_returns_agent_times_with_results_and_events(client, repo):  # noqa: F811
    run_id = repo.create_run("Acme")
    repo.update_run(run_id, status="running")
    repo.set_state(run_id, {"timeline": TIMELINE[:2], "current_agent": "client_collector"})
    repo.save_artifact(run_id, "need_matrix", {"services": [{"id": "S1"}], "credentials": []})
    body = client.get(f"/api/runs/{run_id}/progress", headers=H).get_json()
    analyst = body["agent_times"][0]
    assert analyst["agent"] == "company_analyst" and analyst["duration_seconds"] == 20.0
    assert analyst["result"] == "1 service and 0 credentials of the seller listed"
    assert body["events"][0]["text"] == "Company Context Extraction: Started"
    assert "agents" in body and "stages" in body  # older fields kept


# ── 5. research in the runs list ──


@pytest.mark.parametrize(
    "research,expected",
    [
        (None, None),
        ({"status": "skipped", "outcome_before": {"outcome": "Monitor", "rule": 5},
          "outcome_after": {"outcome": "Monitor", "rule": 5}}, "skipped"),
        ({"status": "completed", "added": [], "disputes": []}, "found_nothing_new"),
        ({"status": "completed", "added": [{"what": "need:N9"}],
          "outcome_before": {"outcome": "Monitor"}, "outcome_after": {"outcome": "Monitor"}},
         "found_new"),
        ({"status": "completed", "added": [{"what": "need:N9"}],
          "outcome_before": {"outcome": "Insufficient Evidence", "rule": 2},
          "outcome_after": {"outcome": "Qualify Further", "rule": 4}}, "changed_outcome"),
        ({"status": "failed"}, "failed"),
    ],
)  # fmt: skip
def test_runs_list_says_what_research_did(client, repo, research, expected):  # noqa: F811
    run_id = repo.create_run("Acme")
    if research:
        repo.save_artifact(run_id, "research", research)
    [row] = client.get("/api/runs", headers=H).get_json()["runs"]
    assert row["research"] == expected
    assert row["outcome_before_research"] == (research or {}).get("outcome_before")
    assert row["outcome_after_research"] == (research or {}).get("outcome_after")


# ── 6. the final result ──


def test_a_run_without_a_decision_has_no_final_decision_or_crm(client, repo):  # noqa: F811
    run_id = repo.create_run("Acme")
    final = client.get(f"/api/runs/{run_id}", headers=H).get_json()["final"]
    assert final == {"status": "queued", "finished": False, "decision": None,
                     "outcome": None, "crm": None}  # fmt: skip


def test_final_shows_the_override_and_the_pushed_lead(crm_setup, repo):  # noqa: F811
    web, run_id, _ = crm_setup
    repo.save_artifact(run_id, "outcome", {"outcome": "Monitor", "rule": 5})
    url = _approve(web, run_id, override_outcome="Pursue",
                   override_reason="Signed letter of intent")["crm"]["authorize_url"]  # fmt: skip
    _callback(web, _state(url))
    final = web.get(f"/api/runs/{run_id}").get_json()["final"]
    assert final["outcome"] == {"original": {"outcome": "Monitor", "rule": 5}, "final": "Pursue",
                                "changed": True, "override_reason": "Signed letter of intent"}  # fmt: skip
    assert final["crm"]["result"] == "sent" and final["crm"]["lead"]["lead_id"] == "123"


# ── 7. audit events and their source ──


def test_run_start_records_the_name_and_document_names(client, repo, embedder):  # noqa: F811
    _put_docs(client, ("seller.txt", b"We forecast demand."))
    up = client.post("/api/upload/client", headers=H, content_type="multipart/form-data",
                     data={"file": (io.BytesIO(b"Acme plans to grow."), "acme.txt")}).get_json()  # fmt: skip
    r = client.post("/api/run", headers=H, json={"org_name": "Acme", "actor": "Priya",
                                                  "upload_ids": [up["upload_id"]]})  # fmt: skip
    run_id = r.get_json()["run_id"]
    [event] = client.get(f"/api/runs/{run_id}", headers=H).get_json()["audit"]
    assert event["event"] == "run_started" and event["source"] == "person"
    assert event["actor"] == "Priya"
    assert event["detail"]["client_documents"] == ["acme.txt"]
    assert event["detail"]["seller_documents"] == ["seller.txt"]
    assert "Acme plans to grow" not in str(event)  # names only, never text
    # Visitors see counts and no name.
    repo.set_public_sample(run_id, True)
    [public] = client.get("/api/audit").get_json()["events"]
    assert public["actor"] == "Requester" and public["detail"]["client_documents"] == 1


def test_run_start_refuses_a_name_that_is_not_text(client):  # noqa: F811
    r = client.post("/api/run", headers=H, json={"org_name": "Acme", "actor": 5})
    assert r.status_code == 400


def test_every_audit_event_has_a_source():
    from edge.run_view import audit_source

    assert audit_source("approved") == "person"
    assert audit_source("research_summary") == "agent"
    assert audit_source("first_outcome") == "system"
    assert audit_source("crm_push") == "zoho"
    assert audit_source("something_new") == "system"


def test_the_pipeline_records_outcome_research_and_claim_events(pipeline, repo, monkeypatch):  # noqa: F811
    run_id = with_need(monkeypatch, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    events = {e["event"]: e["detail"] for e in repo.list_audit(run_id)}
    assert events["first_outcome"]["outcome"] == "Monitor"
    assert events["first_outcome"]["rule"] == 5
    assert events["research_summary"]["status"] in ("skipped", "completed", "failed")
    assert events["cross_check_summary"]["check_status"] == "Not cross-checked"
    assert events["final_outcome"] == {"outcome": "Monitor", "rule": 5}


# ── 8. each agent's one-line result ──


def test_agent_results_are_built_from_stored_data_or_null():
    from edge.run_view import agent_results

    times = [{"agent": a} for a in ("company_analyst", "client_collector", "client_synthesizer",
                                    "scorer", "advocate", "researcher", "auditor", "reporter",
                                    "outreach_strategist")]  # fmt: skip
    arts = {
        "need_matrix": {"services": [1, 2], "credentials": [1], "needs": [{"id": "N1"}],
                        "facts": [], "requirements": [], "timing": {"signals": []},
                        "counts": {"direct": 1}},
        "review": {"review_status": "completed", "accepted": [{"role": "Advocate"}],
                   "rejected": [{"role": "Advocate"}, {"role": "Skeptic"}]},
        "research": {"status": "completed", "usage": {"searches": 4, "page_reads": 2},
                     "added": [{"what": "need:N2"}],
                     "outcome_before": {"outcome": "Insufficient Evidence"},
                     "outcome_after": {"outcome": "Qualify Further"}},
        "report": {"approver_note": {"note": "n", "verify_first": ["a", "b"]}},
    }  # fmt: skip
    out = {r["agent"]: r["result"] for r in agent_results(times, arts, {"news": 1, "web_x": 3})}
    assert out["company_analyst"] == "2 services and 1 credential of the seller listed"
    assert out["client_collector"] == "3 web results and 1 news item collected"
    assert out["scorer"] == "Needs labelled: 1 Direct, 0 Partial, 0 None, 0 Unknown"
    assert out["advocate"] == "2 challenges, 1 accepted by the arbiter"
    assert out["researcher"] == (
        "4 searches, 2 pages read, 1 finding added; outcome Insufficient Evidence to Qualify Further"
    )
    assert out["auditor"] == "Approver note written, 2 facts to check first"
    assert out["outreach_strategist"] is None  # no outcome stored: nothing is guessed
    empty = {r["agent"]: r["result"] for r in agent_results(times, {}, None)}
    assert set(empty.values()) == {None}


# ── 9. reasons to go ahead and to hold back ──


def test_reasons_come_only_from_judged_claims():
    from edge.run_view import reasons

    cc = {
        "claims": [
            {"id": "N1", "item": "N1", "kind": "need", "claim": "The client needs: X."},
            {"id": "N1:match", "item": "N1", "kind": "match", "claim": "S covers N1."},
            {"id": "N2:match", "item": "N2", "kind": "match", "claim": "S covers N2."},
            {"id": "timing:0", "item": "timing:0", "kind": "timing", "claim": "A tender."},
            {"id": "size", "item": "size", "kind": "deal_breaker", "claim": "About 50 staff."},
            {"id": "R1:seller", "item": "R1", "kind": "requirement", "claim": "Seller has ISO."},
            {"id": "challenge:0", "item": "N1", "kind": "challenge", "claim": "Wrong."},
            {"id": "N3:match", "item": "N3", "kind": "match", "claim": "Unjudged."},
        ],
        "verdicts": [
            {"id": "N1", "supported": True}, {"id": "N1:match", "supported": True},
            {"id": "N2:match", "supported": False, "reason": "No beef."},
            {"id": "timing:0", "supported": True}, {"id": "size", "supported": True},
            {"id": "R1:seller", "supported": True}, {"id": "challenge:0", "supported": True},
        ],
    }  # fmt: skip
    matrix = {"requirements": [{"id": "R1", "status": "met"}]}
    outcome = {"deal_breakers": {"size": {"status": "proven"}}}
    r = reasons(cc, matrix, outcome)
    assert [x["claim_id"] for x in r["go_ahead"]] == ["N1:match", "timing:0", "R1:seller"]
    assert [x["claim_id"] for x in r["hold_back"]] == ["N2:match", "size"]
    assert r["hold_back"][0]["text"] == "Not supported: S covers N2."
    assert r["hold_back"][0]["why"] == "No beef."
    # N1 is a real need, but nothing in this matrix says the seller covers it
    assert [(x["claim_id"], x["why"]) for x in r["left_out"]] == [
        ("N1", "The need is real, but the seller's services do not cover it (labelled None).")
    ]
    assert reasons(None, None, None)["go_ahead"] is None
    assert reasons(None, None, None)["hold_back"] is None


def test_the_run_view_returns_reasons_and_agent_results(client, repo):  # noqa: F811
    run_id = repo.create_run("Acme")
    repo.save_artifact(run_id, "cross_check", CC)
    body = client.get(f"/api/runs/{run_id}", headers=H).get_json()
    assert body["reasons"]["reason"] is None and isinstance(body["reasons"]["go_ahead"], list)
    assert [a["agent"] for a in body["agent_results"]][0] == "company_analyst"


# ── 10. the lead Zoho will receive ──


def test_the_preview_is_exactly_what_the_push_sends(crm_setup, repo, monkeypatch):  # noqa: F811
    web, run_id, http = crm_setup
    _approve(web, run_id)
    preview = web.get(f"/api/runs/{run_id}/crm/preview").get_json()["lead"]
    assert preview["module"] == "Leads" and preview["operation"] == "upsert"
    assert preview["duplicate_check_fields"] == ["Company"]
    url = web.post(f"/api/runs/{run_id}/crm/connect").get_json()["authorize_url"]
    _callback(web, _state(url))
    [(_, _, sent)] = [c for c in http.calls if c[1].endswith("/Leads/upsert")]
    assert sent["json"]["data"] == [preview["fields"]]
    assert sent["json"]["duplicate_check_fields"] == preview["duplicate_check_fields"]


def test_preview_with_custom_fields_and_before_the_analysis(client, repo, monkeypatch):  # noqa: F811
    run_id = repo.create_run("Acme")
    assert client.get(f"/api/runs/{run_id}/crm/preview", headers=H).status_code == 409
    lead = crm.Lead("Acme", run_id, "Pursue", "Cross-checked", "d")
    monkeypatch.setenv("ZOHO_CUSTOM_FIELDS", "on")
    fields = crm.lead_preview(lead)["fields"]
    assert fields["EDGE_Verdict"] == "Pursue" and fields["EDGE_Run_ID"] == run_id
    assert (
        crm.ZohoCrmAdapter("t", "https://x", http=FakeHttp(), custom_fields=True)._record(lead)
        == fields
    )
    assert ENV  # the fake Zoho settings stay test-only


# ── fixes after the review of live run e749db64 (owner, 2026-12-27) ──
# Shaped like that run: rule 4 cited mandatory requirement R1 (unknown); 5 claims were
# confirmed; the Researcher found a stated priority on a page it read.
E749_MATRIX = {
    "needs": [
        {"id": "N1", "kind": "stated_priority", "statement": "Faster drive-thru service",
         "source_id": "web_company_overview:0", "match": {"label": "Direct", "service_id": "S1"}},
        {"id": "N2", "kind": "passing_mention", "statement": "Plant-based menu",
         "source_id": "news:1", "match": {"label": "Partial", "service_id": "S2"}},
        {"id": "N3", "kind": "stated_priority", "statement": "Expand to 500 stores in Europe",
         "source_id": "research_page:0", "url": "https://jollibee.example/plans",
         "found_by": "researcher", "match": {"label": "Partial", "service_id": "S1"}},
    ],
    "services": [{"id": "S1", "statement": "Kitchen automation"},
                 {"id": "S2", "statement": "Menu R&D"}],
    "requirements": [{"id": "R1", "statement": "Suppliers must do business lawfully",
                      "level": "mandatory", "scope": "all", "status": "unknown",
                      "source_id": "web_enterprise_procurement_context:0"}],
    "timing": {"window_months": 6, "signals": [
        {"statement": "Jollibee opens a supplier tender for kitchen equipment",
         "date": "2027-03-02", "within_window": True, "source_id": "news:0"},
    ]},
}  # fmt: skip
E749_OUTCOME = {
    "outcome": "Qualify Further",
    "rule": 4,
    "reason": "Mandatory supplier requirement(s) unresolved: R1 (unknown).",
    "deal_breakers": {"size": {"status": "clear"}, "regulation": {"status": "not_applicable"},
                      "distress": {"status": "clear"}},
    "requirements": [{"id": "R1", "statement": "Suppliers must do business lawfully",
                      "level": "mandatory", "scope": "all", "status": "unknown",
                      "plan": False, "gating": "open"}],
    "disputed": [],
    "gaps": [{"kind": "requirement", "id": "R1",
              "text": "R1 (unknown): Suppliers must do business lawfully"}],
}  # fmt: skip
E749_CC = {
    "claims": [
        {"id": "N1", "item": "N1", "kind": "need", "claim": "The client needs: faster service."},
        {"id": "N1:match", "item": "N1", "kind": "match", "claim": "S1 addresses N1."},
        {"id": "N2:match", "item": "N2", "kind": "match", "claim": "S2 covers part of N2."},
        {"id": "N3", "item": "N3", "kind": "need", "claim": "The client needs: Europe."},
        {"id": "R1", "item": "R1", "kind": "requirement", "claim": "Jollibee requires: lawful."},
        {"id": "timing:0", "item": "timing:0", "kind": "timing",
         "claim": "The client has a current buying signal: tender (dated 2027-03-02)."},
        {"id": "challenge:0", "item": "N2", "kind": "challenge", "claim": "Wrong."},
    ],
    "verdicts": [
        {"id": "N1", "supported": True}, {"id": "N1:match", "supported": True},
        {"id": "N2:match", "supported": False, "reason": "The menu text is about a rival."},
        {"id": "N3", "supported": True}, {"id": "R1", "supported": True},
        {"id": "timing:0", "supported": True}, {"id": "challenge:0", "supported": True},
    ],
}  # fmt: skip
E749_LINKS = [
    {"source_id": "news:0", "kind": "news", "links": [{"url": "https://news.example/t"}]},
    {"source_id": "research_page:0", "kind": "research_page",
     "links": [{"url": "https://jollibee.example/plans"}]},
]  # fmt: skip


def test_hold_back_starts_with_the_blocker_that_decided_the_outcome():
    from edge.run_view import reasons

    r = reasons(E749_CC, E749_MATRIX, E749_OUTCOME, E749_LINKS)
    first = r["hold_back"][0]
    assert (first["item"], first["deciding"], first["basis"], first["rule"]) == (
        "R1", True, "rule", 4)  # fmt: skip
    assert first["text"] == (
        "Mandatory supplier requirement R1 is unknown: Suppliers must do business lawfully"
    )
    assert first["status"] == "unknown"
    assert first["claim_ids"] == ["R1"]  # the confirmed client claim, merged, not repeated
    # then the rejected claim, once
    assert [(h["item"], h["deciding"], h["basis"]) for h in r["hold_back"]] == [
        ("R1", True, "rule"), ("N2", False, "cross_check")]  # fmt: skip
    assert r["hold_back"][1]["why"] == "The menu text is about a rival."


def test_every_confirmed_claim_is_listed_once_with_the_researchers_priority_and_its_link():
    from edge.run_view import reasons

    r = reasons(E749_CC, E749_MATRIX, E749_OUTCOME, E749_LINKS)
    confirmed = {v["id"] for v in E749_CC["verdicts"] if v["supported"]} - {"challenge:0"}
    listed = [x["claim_id"] for x in r["go_ahead"] + r["left_out"]]
    listed += [i for h in r["hold_back"] for i in h["claim_ids"] if i in confirmed]
    assert sorted(listed) == sorted(confirmed) and len(listed) == 5
    go = {x["claim_id"]: x for x in r["go_ahead"]}
    assert set(go) == {"N1", "N1:match", "N3", "timing:0"}
    n3 = go["N3"]
    assert n3["text"] == (
        "Confirmed client stated priority, found by the Researcher: Expand to 500 stores in Europe"
    )
    assert (n3["source_id"], n3["url"]) == ("research_page:0", "https://jollibee.example/plans")
    assert r["left_out"] == []


def test_a_confirmed_claim_left_out_says_why():
    from edge.run_view import reasons

    cc = {**E749_CC, "verdicts": [{**v, "supported": True} if v["id"] == "N2:match" else v
                                  for v in E749_CC["verdicts"]]}  # fmt: skip
    cc["claims"] = cc["claims"] + [{"id": "N2", "item": "N2", "kind": "need", "claim": "x"}]
    cc["verdicts"] = cc["verdicts"] + [{"id": "N2", "supported": True}]
    matrix = {**E749_MATRIX, "needs": [
        {**n, "match": {"label": "None"}} if n["id"] == "N2" else n for n in E749_MATRIX["needs"]
    ]}  # fmt: skip
    r = reasons(cc, matrix, E749_OUTCOME, E749_LINKS)
    assert [(x["claim_id"], x["why"]) for x in r["left_out"]] == [
        ("N2", "The need is real, but the seller's services do not cover it (labelled None).")
    ]


def test_timing_reasons_show_the_stored_signal_month_and_source():
    from edge.run_view import reasons

    r = reasons(E749_CC, E749_MATRIX, E749_OUTCOME, E749_LINKS)
    [t] = [x for x in r["go_ahead"] if x["kind"] == "timing"]
    assert t["text"] == (
        "Jollibee opens a supplier tender for kitchen equipment (March 2027, source news:0)"
    )
    assert (t["month"], t["date"], t["source_id"], t["url"]) == (
        "March 2027", "2027-03-02", "news:0", "https://news.example/t")  # fmt: skip
    assert "buying signal" not in t["text"]


@pytest.mark.parametrize(
    ("outcome", "deciding"),
    [
        ({"rule": 4, "deal_breakers": {"size": {"status": "unknown"}},
          "requirements": E749_OUTCOME["requirements"]}, ["size"]),  # fmt: skip
        ({"rule": 1, "deal_breakers": {"distress": {"status": "proven"}}}, ["distress"]),
        ({"rule": 2, "reason": "0 proven client need(s), 1 proven service(s)."}, [None]),
        ({"rule": 5, "reason": "No dated timing signal in the last 6 months."}, [None]),
        ({"rule": 4, "reason": "No Direct stated-priority match is confirmed by the cross-check.",
          "gaps": [{"kind": "unconfirmed", "id": "N1", "text": "N1: not confirmed."}]}, ["N1"]),
        ({"rule": 6}, []),
    ],
)  # fmt: skip
def test_the_deciding_blocker_follows_the_rule(outcome, deciding):
    from edge.run_view import reasons

    hold = reasons(None, E749_MATRIX, outcome)["hold_back"]
    assert [h["item"] for h in hold if h["deciding"]] == deciding
    assert all(not h["deciding"] for h in hold[len(deciding) :])


def test_reasons_for_an_older_outcome_without_requirements_still_load():
    from edge.run_view import reasons

    old = {"outcome": "Qualify Further", "rule": 4, "deal_breakers": {"size": {"status": "clear"}}}
    r = reasons(CC, {"needs": []}, old)
    assert r["hold_back"][0] == {
        "claim_id": None, "claim_ids": [], "item": None, "kind": "need_match",
        "text": "No stated priority has a Direct match.", "why": None, "status": None,
        "basis": "rule", "rule": 4, "deciding": True,
    }  # fmt: skip


def test_an_unmeasured_time_is_null_not_0_s():
    from edge.progress import agent_times, stages

    now = T0 + timedelta(seconds=100)
    same = [{"stage": "Review — Started", "timestamp": at(40)},
            {"stage": "Review — Complete", "timestamp": at(40)}]  # fmt: skip
    times = {a["agent"]: a for a in agent_times(stages(same, False, now), now)}
    assert times["advocate"]["duration_seconds"] is None
    assert times["advocate"]["started_at"] == at(40)


def test_the_research_completed_event_has_its_stored_time_or_null():
    from edge.progress import events

    new = {"status": "completed", "reason": "done", "steps": [], "ended_at": at(65)}
    [done] = [e for e in events(TIMELINE, [], new) if e["text"].startswith("Research")]
    assert done["at"] == at(65)
    old = {"status": "completed", "reason": "done", "steps": []}  # stored before the fix
    [done] = [e for e in events(TIMELINE, [], old) if e["text"].startswith("Research")]
    assert done["at"] is None


# ── the runs list: the outcome's reason and its open items (owner, 2026-12-27) ──


def test_runs_rows_carry_the_stored_reason_and_the_open_item_count(client, repo):  # noqa: F811
    from edge.outreach import client_rejected_requirements, open_items

    new = repo.create_run("Jollibee")
    repo.save_artifact(new, "outcome", E749_OUTCOME)
    repo.save_artifact(new, "need_matrix", E749_MATRIX)
    repo.save_artifact(new, "cross_check", E749_CC)
    old = repo.create_run("Acme")  # no stored outcome: made before 0012, or failed early
    rows = {r["run_id"]: r for r in client.get("/api/runs", headers=H).get_json()["runs"]}
    expected = open_items(
        E749_OUTCOME, E749_MATRIX, client_rejected_requirements(E749_MATRIX, E749_CC)
    )
    assert rows[new]["outcome_reason"] == E749_OUTCOME["reason"]
    assert rows[new]["open_items"] == len(expected) > 0
    assert (rows[old]["outcome_reason"], rows[old]["open_items"]) == (None, None)


# ── structured Researcher events (owner, 2026-12-27) ──


def test_researcher_events_carry_structured_fields_and_keep_their_text():
    from edge.progress import events

    live = [e for e in events(TIMELINE, STEPS, None) if e["agent"] == "researcher"]
    assert all(e["text"] for e in live)
    refused = [e for e in live if e["kind"] == "stopped"][0]
    assert refused["refused"] is True and refused["reason"] == "read a search result first"
    assert refused["action"] == "read_page"
    research = {"status": "completed", "reason": "done", "steps": [
        {"n": 1, "action": "search", "item": "N1", "query": "q", "started_at": at(60),
         "reason": "MODEL TEXT", "check": {"answer": "confirmed", "reason": "PAGE TEXT"}},
        {"n": 2, "action": "read_page", "item": "N1", "url": "https://a.example/p",
         "started_at": at(61), "rejected": "read a search result first"},
    ]}  # fmt: skip
    out = [e for e in events(TIMELINE, STEPS, research) if e["kind"] in ("step", "stopped")]
    out = [e for e in out if e["agent"] == "researcher"]
    assert "PAGE TEXT" not in str(out) and "MODEL TEXT" not in str(out)
    assert out[0] | {"text": None, "at": None} == {
        "at": None, "agent": "researcher", "kind": "step", "text": None, "action": "search",
        "item": "N1", "direction": None, "query": "q", "url": None, "refused": False, "reason": None,
        "answer": "confirmed",
    }  # fmt: skip
    assert (out[1]["url"], out[1]["refused"], out[1]["reason"]) == (
        "https://a.example/p", True, "read a search result first",
    )  # fmt: skip


def test_an_old_researcher_line_without_the_step_shape_stays_a_plain_line():
    from edge.progress import events

    old = [{"agent": "researcher", "tool": "search", "kind": "research",
            "detail": "searched for something", "timestamp": at(60)}]  # fmt: skip
    [e] = [e for e in events([], old, None) if e["agent"] == "researcher"]
    assert e == {"at": at(60), "agent": "researcher", "kind": "step",
                 "text": "searched for something"}  # fmt: skip


# ── first-call questions with their stored outcome change (owner, 2026-12-27) ──


def test_outreach_questions_carry_their_item_and_only_the_stored_change(client, repo):  # noqa: F811
    from edge.outreach import client_rejected_requirements, open_items

    change = {"kind": "check", "item": "R1", "if": "R1 is found met", "outcome": "Monitor",
              "rule": 5, "subject": "lawful", "text": "If R1 is found met: Monitor (rule 5)."}  # fmt: skip
    outcome = E749_OUTCOME | {"could_change": [change]}
    run_id = repo.create_run("Jollibee")
    repo.save_artifact(run_id, "outcome", outcome)
    repo.save_artifact(run_id, "need_matrix", E749_MATRIX)
    repo.save_artifact(run_id, "cross_check", E749_CC)
    items = open_items(outcome, E749_MATRIX, client_rejected_requirements(E749_MATRIX, E749_CC))
    asked = [{"about": items[0]["id"], "open_item": items[0]["text"], "question": "Do you?"},
             {"about": "Q9", "open_item": "Something not listed", "question": "Other?"}]  # fmt: skip
    repo.save_artifact(run_id, "outreach", {"first_call_questions": asked})
    got = client.get(f"/api/runs/{run_id}/outreach", headers=H).get_json()
    first, other = got["first_call_questions"]
    assert first["item"] == "R1"
    assert first["changes"] == [{"if": "R1 is found met", "outcome": "Monitor", "rule": 5}]
    assert "Pursue" not in str(first["changes"])
    assert (other["item"], other["changes"]) == (None, [])
    # A run without a stored outcome keeps its questions unchanged.
    old = repo.create_run("Acme")
    repo.save_artifact(old, "outreach", {"first_call_questions": asked})
    got = client.get(f"/api/runs/{old}/outreach", headers=H).get_json()
    assert got["first_call_questions"] == asked
