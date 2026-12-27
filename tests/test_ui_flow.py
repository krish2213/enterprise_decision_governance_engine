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
    assert _callback(web, _state(url)).headers["Location"] == f"/runs/{run_id}?crm=not_waiting"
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
    assert r.headers["Location"] == f"/runs/{run_id}?crm=expired" and not http.calls
    # One constant decides the path, for the UI branch to switch later.
    monkeypatch.setattr(api, "CRM_RETURN_PATH", "/runs/{run_id}/decision")
    assert _callback(web, repo.create_oauth_state(run_id, -1)).headers["Location"] == (
        f"/runs/{run_id}/decision?crm=expired"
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
    times = {a["agent"]: a for a in agent_times(stages(TIMELINE, False, now), STEPS, now)}
    assert times["company_analyst"]["started_at"] == at(1)
    assert times["company_analyst"]["ended_at"] == at(21)
    assert times["company_analyst"]["duration_seconds"] == 20.0
    assert times["advocate"]["shared_with"] == "skeptic"
    assert times["advocate"]["duration_seconds"] == times["skeptic"]["duration_seconds"] == 10.0
    assert (times["auditor"]["ended_at"], times["reporter"]["started_at"]) == (at(80), at(80))
    assert times["reporter"]["duration_seconds"] == 10.0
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
    assert reasons(None, None, None)["go_ahead"] is None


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
