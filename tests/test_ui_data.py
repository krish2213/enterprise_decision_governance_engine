"""Data for the final UI (owner, 2026-12-26): progress polling, upload counts, the audit
log across runs, a safe error log, open items and source links, run-list figures,
/api/healthz, evidence strength and the Zoho lead. Fakes only; no network."""

from datetime import datetime, timedelta, timezone

import pytest

from tests.fakes import set_created
from tests.pdf_fixture import make_pdf
from tests.test_api_public import H, _finished_run, client  # noqa: F401

T0 = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)


def at(seconds: float) -> str:
    return (T0 + timedelta(seconds=seconds)).isoformat()


@pytest.fixture
def clock(monkeypatch):
    import api

    now = {"t": T0 + timedelta(seconds=100)}
    monkeypatch.setattr(api, "_now", lambda: now["t"])
    return now


def _running(repo, timeline, agent="client_synthesizer", status="running"):
    run_id = repo.create_run("Acme", "P")
    repo.update_run(run_id, status=status)
    set_created(repo, run_id, T0)
    repo.set_state(run_id, {"current_agent": agent, "timeline": timeline})
    return run_id


TIMELINE = [
    {"stage": "Pipeline Initialisation", "timestamp": at(0)},
    {"stage": "Company Context Extraction — Started", "timestamp": at(1)},
    {"stage": "Company Context Extraction — Complete", "timestamp": at(21)},
    {"stage": "Client Data Collection — Started", "timestamp": at(21)},
    {"stage": "Client Data Collection — Complete", "timestamp": at(51)},
    {"stage": "Client Context Synthesis — Started", "timestamp": at(52)},
]


# ── 1. progress ──


def test_progress_lists_the_fixed_stages_with_status_and_times(client, repo, clock):  # noqa: F811
    from edge.progress import PROGRESS_STAGES

    run_id = _running(repo, TIMELINE)
    p = client.get(f"/api/runs/{run_id}/progress", headers=H).get_json()
    assert [s["key"] for s in p["stages"]] == [s[0] for s in PROGRESS_STAGES]
    by = {s["key"]: s for s in p["stages"]}
    assert by["company_context"] | {} == {
        "key": "company_context", "label": "Company context", "status": "done",
        "started_at": at(1), "ended_at": at(21), "duration_seconds": 20.0,
    }  # fmt: skip
    assert by["client_collection"]["duration_seconds"] == 30.0
    synth = by["client_synthesis"]
    assert synth["status"] == "running" and synth["duration_seconds"] == 48.0  # to now
    assert by["review"]["status"] == "pending" and by["review"]["started_at"] is None
    assert p["stages_left"] == len(PROGRESS_STAGES) - 2
    assert p["current_agent"] == "client_synthesizer" and p["running"] is True
    assert p["elapsed_seconds"] == 100.0  # from when the analysis was created to now


def test_progress_after_a_failure_shows_the_failed_stage_and_what_never_ran(client, repo, clock):  # noqa: F811
    timeline = TIMELINE + [{"stage": "Need Matching — Started", "timestamp": at(60)}]
    run_id = _running(repo, timeline, status="failed")
    stages = {
        s["key"]: s
        for s in client.get(f"/api/runs/{run_id}/progress", headers=H).get_json()["stages"]
    }
    assert stages["client_synthesis"]["status"] == "failed"  # started, never ended
    assert stages["need_matching"]["status"] == "failed"
    assert stages["review"]["status"] == "not_run"


def test_progress_marks_skipped_and_explicit_ends(client, repo, clock):  # noqa: F811
    timeline = [
        {"stage": "Research — Started", "timestamp": at(10)},
        {"stage": "Research — Skipped", "timestamp": at(11)},
        {"stage": "Outreach Drafting — Skipped (outcome: Monitor)", "timestamp": at(20)},
        {"stage": "Pipeline — Awaiting approval", "timestamp": at(30)},
    ]
    run_id = _running(repo, timeline, status="awaiting_approval")
    p = client.get(f"/api/runs/{run_id}/progress", headers=H).get_json()
    by = {s["key"]: s for s in p["stages"]}
    assert by["research"]["status"] == "skipped" and by["research"]["duration_seconds"] == 1.0
    assert by["outreach"]["status"] == "skipped" and by["outreach"]["duration_seconds"] is None
    assert p["running"] is False and p["elapsed_seconds"] == 30.0  # created to the last entry


def test_progress_gives_each_agents_first_start_and_the_current_tool(client, repo, clock):  # noqa: F811
    run_id = _running(repo, TIMELINE)
    for agent, tool in [("company_analyst", "read_docs"), ("client_collector", "news"),
                        ("company_analyst", "late"), ("client_synthesizer", "reasoning")]:  # fmt: skip
        repo.add_step(run_id, agent, tool, "detail text", "tool")
    p = client.get(f"/api/runs/{run_id}/progress", headers=H).get_json()
    assert [a["agent"] for a in p["agents"]] == [
        "company_analyst", "client_collector", "client_synthesizer",
    ]  # fmt: skip
    assert all(a["started_at"] for a in p["agents"]) and set(p["agents"][0]) == {
        "agent",
        "started_at",
    }
    assert p["current_tool"] == {"agent": "client_synthesizer", "tool": "reasoning"}
    assert "detail text" not in str(p)


def test_progress_findings_are_short_and_real(client, repo, clock):  # noqa: F811
    run_id = _running(repo, TIMELINE)
    p = client.get(f"/api/runs/{run_id}/progress", headers=H).get_json()
    assert p["findings"] == []  # nothing decided yet: nothing invented
    repo.save_artifact(run_id, "need_matrix", {
        "needs": [{"id": "N1"}, {"id": "N2"}], "services": [{"id": "S1"}],
        "counts": {"direct": 1, "partial": 1, "none": 0, "unknown": 0},
    })  # fmt: skip
    repo.save_artifact(run_id, "outcome", {"outcome": "Qualify Further", "rule": 4})
    repo.save_artifact(run_id, "cross_check", {"check_status": "Cross-checked"})
    repo.save_artifact(run_id, "research", {"status": "skipped", "reason": "No open item."})
    f = client.get(f"/api/runs/{run_id}/progress", headers=H).get_json()["findings"]
    assert f == [
        "2 client needs found: 1 direct, 1 partial, 0 none, 0 unknown",
        "1 service of the seller found",
        "Outcome so far: Qualify Further (rule 4)",
        "Cross-check: Cross-checked",
        "Research: skipped (No open item.)",
    ]


def test_progress_never_builds_evidence(client, repo, clock, monkeypatch):  # noqa: F811
    import edge.public_view as pv

    monkeypatch.setattr(pv, "evidence", lambda *a: pytest.fail("evidence built"))
    run_id = _running(repo, TIMELINE)
    assert client.get(f"/api/runs/{run_id}/progress", headers=H).status_code == 200


def test_progress_follows_the_privacy_rules(client, repo, clock):  # noqa: F811
    run_id = _running(repo, TIMELINE)
    for path in (f"/api/runs/{run_id}/progress", "/api/runs/nope/progress"):
        r = client.get(path)
        assert (r.status_code, r.get_json()) == (404, {"error": "Run not found."})
    repo.set_public_sample(run_id, True)
    assert client.get(f"/api/runs/{run_id}/progress").status_code == 200


# ── 2. upload counts ──


def _upload(client, name, data):  # noqa: F811
    import io

    return client.post("/api/upload", data={"side": "company", "file": (io.BytesIO(data), name)},
                       content_type="multipart/form-data", headers=H)  # fmt: skip


def test_upload_returns_page_and_character_counts(client):  # noqa: F811
    r = _upload(client, "a.pdf", make_pdf("Hello EDGE"))
    assert r.status_code == 200
    assert r.get_json()["read"] == {"pages": 1, "characters": len("Hello EDGE")}
    r = _upload(client, "a.txt", "  Ten chars \n".encode())
    assert r.get_json()["read"] == {"pages": None, "characters": len("Ten chars")}


@pytest.mark.parametrize(
    "name,data,why",
    [
        ("blank.txt", b"   \n\t ", "no readable text"),
        ("blank.pdf", make_pdf(""), "no readable text"),
    ],
)
def test_a_file_with_no_readable_text_is_rejected_with_the_reason(client, name, data, why):  # noqa: F811
    r = _upload(client, name, data)
    assert r.status_code == 400 and why in r.get_json()["error"]


# ── 3. audit across runs ──


def test_audit_lists_events_across_runs_newest_first(client, repo):  # noqa: F811
    a = _finished_run(repo)
    b = repo.create_run("Beta")
    repo.add_audit(b, "rejected", "ana@example.com", {"self_declared_actor": "ana@example.com"})
    rows = client.get("/api/audit", headers=H).get_json()["events"]
    assert rows[0]["run_id"] == b and rows[0]["org_name"] == "Beta"
    assert rows[0]["actor"] == "ana@example.com"  # with the code: unredacted
    assert {r["run_id"] for r in rows} == {a, b}
    stamps = [r["created_at"] for r in rows]
    assert stamps == sorted(stamps, reverse=True)


def test_visitors_see_audit_events_of_public_samples_only_redacted(client, repo):  # noqa: F811
    a = _finished_run(repo)
    b = repo.create_run("Beta")
    repo.add_audit(b, "rejected", "ana@example.com", {})
    assert client.get("/api/audit").get_json()["events"] == []
    repo.set_public_sample(a, True)
    rows = client.get("/api/audit").get_json()["events"]
    assert {r["run_id"] for r in rows} == {a} and "example.com" not in str(rows)
    assert "Beta" not in str(rows)


# ── 4. the error log ──

SECRET_TEXT = "The Company confidentially plans to close twelve plants in the north next year."


def _errors_run(repo, monkeypatch):
    monkeypatch.setenv("EDGE_ACCESS_CODE", "correct-horse-battery")
    run_id = repo.create_run("Acme")
    repo.add_error(run_id, {
        "stage": "outreach", "agent": "outreach_strategist", "error_type": "ValidationError",
        "error_message": f"1 validation error input_value='{SECRET_TEXT}' api_key=sk-live-123 "
                         "code correct-horse-battery",
        "traceback": "Traceback (most recent call last): secret frame",
        "context": {"path": "C:/x", "org_name": "Acme"},
    })  # fmt: skip
    return run_id


def _no_leak(text: str):
    for bad in ("twelve plants", "sk-live-123", "correct-horse-battery", "Traceback", "C:/x"):
        assert bad not in text, bad


def test_the_error_log_has_only_safe_fields_and_needs_the_code(client, repo, monkeypatch):  # noqa: F811
    run_id = _errors_run(repo, monkeypatch)
    assert client.get(f"/api/runs/{run_id}/errors").status_code == 401
    body = client.get(f"/api/runs/{run_id}/errors", headers=H).get_json()
    [e] = body["errors"]
    assert set(e) == {"error_id", "timestamp", "stage", "agent", "error_type", "message"}
    assert (e["stage"], e["agent"], e["error_type"]) == (
        "outreach",
        "outreach_strategist",
        "ValidationError",
    )
    _no_leak(str(body))


def test_the_error_download_is_safe_too(client, repo, monkeypatch):  # noqa: F811
    run_id = _errors_run(repo, monkeypatch)
    r = client.get(f"/api/download/errors_Acme.json?run_id={run_id}", headers=H)
    assert r.status_code == 200
    [e] = r.get_json()
    assert set(e) == {"error_id", "timestamp", "stage", "agent", "error_type", "message"}
    _no_leak(r.get_data(as_text=True))


def test_the_run_view_errors_are_safe_for_everyone(client, repo, monkeypatch):  # noqa: F811
    run_id = _errors_run(repo, monkeypatch)
    body = client.get(f"/api/runs/{run_id}", headers=H).get_json()
    _no_leak(str(body["errors"]))


def test_safe_message_keeps_short_useful_text():
    from edge.errors import safe_message

    assert safe_message("Groq returned HTTP 429") == "Groq returned HTTP 429"
    assert safe_message("") == "Unexpected error; see the server logs."


# ── 5. open items and public source links ──


def test_every_outcome_returns_its_open_items(client, repo):  # noqa: F811
    run_id = repo.create_run("Acme")
    repo.save_artifact(run_id, "outcome", {
        "outcome": "Monitor", "rule": 5,
        "gaps": [{"kind": "timing", "id": "timing", "text": "No dated timing signal."}],
    })  # fmt: skip
    body = client.get(f"/api/runs/{run_id}", headers=H).get_json()
    assert body["open_items"] == [{"id": "Q1", "text": "No dated timing signal."}]
    other = repo.create_run("Beta")
    assert client.get(f"/api/runs/{other}", headers=H).get_json()["open_items"] == []


def test_public_sources_carry_their_links_and_titles_where_known(client, repo):  # noqa: F811
    from edge.search import save_links

    run_id = repo.create_run("Acme")
    news = "Acme opens 40 stores | Acme said it will open 40 stores. | published 2026-12-01 | Wire"
    web = "Acme is a grocer in Leeds. Acme employs 3,000 people."
    repo.add_source(run_id, "news:1", "news", news)
    repo.add_source(run_id, "web_company_overview:2", "web_company_overview", web)
    repo.add_source(run_id, "client_doc:3", "client_doc", "Private plans.")
    repo.add_source(run_id, "news:4", "news", "An article with no saved link")
    repo.add_source(run_id, "research_page:5", "research_page", "A page the Researcher read.")
    save_links(run_id, "news", [{"link": "https://wire.example/a", "title": "Acme opens 40 stores"}],
               None, repo)  # fmt: skip
    save_links(run_id, "web", [
        {"link": "https://acme.example/about", "title": "About Acme", "snippet": "Acme is a grocer in Leeds."},
        {"link": "https://other.example", "title": "Other", "snippet": "Unrelated text."},
    ], None, repo)  # fmt: skip
    repo.save_artifact(run_id, "need_matrix", {"needs": [
        {"id": "N1", "found_by": "researcher", "source_id": "research_page:5",
         "url": "https://acme.example/plans"},
    ]})  # fmt: skip
    sources = client.get(f"/api/runs/{run_id}", headers=H).get_json()["sources"]
    by = {s["source_id"]: s for s in sources}
    # publisher is null: this result came without one (as links stored before 2026-12-27)
    assert by["news:1"]["links"] == [
        {"url": "https://wire.example/a", "title": "Acme opens 40 stores", "publisher": None,
         "direct_url": "https://wire.example/a"}
    ]  # fmt: skip
    assert by["web_company_overview:2"]["links"] == [
        {"url": "https://acme.example/about", "title": "About Acme", "publisher": None,
         "direct_url": "https://acme.example/about"}
    ]  # fmt: skip
    assert by["news:4"]["links"] == []  # no link saved: none is guessed
    assert by["research_page:5"]["links"] == [
        {"url": "https://acme.example/plans", "title": None, "publisher": None,
         "direct_url": "https://acme.example/plans"}
    ]  # fmt: skip
    assert "client_doc:3" not in by  # never client documents
    assert "Private plans" not in str(sources)


# ── 6. the runs list ──


def test_runs_list_adds_run_time_claims_and_cross_check_counts(client, repo):  # noqa: F811
    run_id = repo.create_run("Acme")
    repo.update_run(run_id, status="awaiting_approval")
    repo.set_state(run_id, {"timeline": [{"stage": "a", "timestamp": at(0)},
                                         {"stage": "b", "timestamp": at(95.5)}]})  # fmt: skip
    repo.save_artifact(run_id, "need_matrix", {
        "needs": [{"id": "N1"}], "services": [{"id": "S1"}, {"id": "S2"}],
        "dropped": [{"reason": "quote_not_in_source"}],
    })  # fmt: skip
    repo.save_artifact(run_id, "cross_check", CC)
    [row] = client.get("/api/runs", headers=H).get_json()["runs"]
    assert row["run_seconds"] == 95.5
    assert (row["claims_verified"], row["claims_total"]) == (3, 4)
    assert row["cross_check"] == {"confirmed": 4, "rejected": 1, "unchecked": 1}


def test_a_running_run_has_no_run_time_yet(client, repo):  # noqa: F811
    run_id = _running(repo, TIMELINE)
    [row] = [
        r for r in client.get("/api/runs", headers=H).get_json()["runs"] if r["run_id"] == run_id
    ]
    assert row["run_seconds"] is None


# ── 7. /api/healthz ──


def test_api_healthz_matches_healthz(client):  # noqa: F811
    a, b = client.get("/healthz"), client.get("/api/healthz")
    assert (a.status_code, a.get_json()) == (b.status_code, b.get_json())


# ── 8. evidence strength ──

CC = {
    "claims": [{"id": i, "kind": k} for i, k in [
        ("N1", "need"), ("N1:match", "match"), ("size", "deal_breaker"), ("timing:0", "timing"),
        ("R1", "requirement"), ("R1:seller", "requirement"), ("challenge:0", "challenge"),
    ]],
    "verdicts": [{"id": i, "supported": s} for i, s in [
        ("N1", True), ("N1:match", True), ("size", True), ("timing:0", False), ("R1", True),
        ("challenge:0", False),
    ]],
    "unchecked": ["R1:seller"],
}  # fmt: skip
NEEDS = {"needs": [{"id": "N1"}]}


def test_evidence_strength_counts_confirmed_over_all_claims_without_challenges():
    from edge.public_view import evidence_strength

    s = evidence_strength(CC, NEEDS)
    assert s == {"percent": 67, "confirmed": 4, "total": 6, "band": "Medium", "reason": None}


@pytest.mark.parametrize("confirmed,band", [(2, "Low"), (3, "Medium"), (4, "High"), (5, "High")])
def test_evidence_strength_bands(confirmed, band):
    from edge.public_view import evidence_strength

    claims = [{"id": f"F{i}", "kind": "need"} for i in range(5)]
    cc = {
        "claims": claims,
        "verdicts": [{"id": f"F{i}", "supported": i < confirmed} for i in range(5)],
    }
    assert evidence_strength(cc, NEEDS)["band"] == band  # 40, 60, 80, 100 percent


@pytest.mark.parametrize(
    "cc,matrix,why",
    [
        (CC, {"needs": []}, "No proven client need"),
        (CC, {"needs": [{"id": "N1", "unconfirmed": True}]}, "No proven client need"),
        ({"claims": CC["claims"][:4], "verdicts": CC["verdicts"]}, NEEDS, "Fewer than 5"),
        (None, NEEDS, "not cross-checked"),
    ],
)
def test_evidence_strength_is_null_with_a_reason(cc, matrix, why):
    from edge.public_view import evidence_strength

    s = evidence_strength(cc, matrix)
    assert s["percent"] is None and s["band"] is None and why in s["reason"]


def test_evidence_strength_is_returned_and_never_used_by_the_outcome(client, repo):  # noqa: F811
    import inspect

    import edge.outcome
    import main

    run_id = repo.create_run("Acme")
    repo.save_artifact(run_id, "cross_check", CC)
    repo.save_artifact(run_id, "need_matrix", NEEDS)
    assert (
        client.get(f"/api/runs/{run_id}", headers=H).get_json()["evidence_strength"]["percent"]
        == 67
    )
    for module in (edge.outcome, main):
        assert "evidence_strength" not in inspect.getsource(module)


# ── 9. the Zoho lead ──


def test_a_pushed_lead_returns_its_real_id_and_no_link_until_the_format_is_confirmed(client, repo):  # noqa: F811
    import edge.crm

    run_id = repo.create_run("Acme")
    repo.save_artifact(run_id, "zoho", {"status": "success", "zoho_lead_id": "5725767000000123",
                                        "adapter": "zoho", "approver": {"email": "a@b.c"}})  # fmt: skip
    lead = client.get(f"/api/runs/{run_id}", headers=H).get_json()["crm_lead"]
    assert edge.crm.ZOHO_LEAD_URL is None  # not confirmed by a real push yet
    assert lead == {"status": "success", "lead_id": "5725767000000123", "link": None,
                    "link_reason": "The Zoho lead link format is not confirmed yet."}  # fmt: skip


def test_a_confirmed_link_format_gives_a_link(client, repo, monkeypatch):  # noqa: F811
    import edge.crm

    monkeypatch.setattr(edge.crm, "ZOHO_LEAD_URL", "https://crm.example/lead/{lead_id}")
    run_id = repo.create_run("Acme")
    repo.save_artifact(
        run_id, "zoho", {"status": "success", "zoho_lead_id": "77", "adapter": "zoho"}
    )
    lead = client.get(f"/api/runs/{run_id}", headers=H).get_json()["crm_lead"]
    assert lead["link"] == "https://crm.example/lead/77" and lead["link_reason"] is None


@pytest.mark.parametrize(
    "zoho",
    [
        None,
        {"status": "success", "zoho_lead_id": "mock-abc", "adapter": "mock"},
        {"status": "failed", "error": "HTTP 401", "adapter": "zoho"},
        {"status": "success", "zoho_lead_id": None, "adapter": "zoho"},
    ],
)
def test_no_lead_id_is_ever_made_up(client, repo, zoho):  # noqa: F811
    run_id = repo.create_run("Acme")
    if zoho:
        repo.save_artifact(run_id, "zoho", zoho)
    lead = client.get(f"/api/runs/{run_id}", headers=H).get_json()["crm_lead"]
    assert lead["lead_id"] is None and lead["link"] is None
    assert lead["status"] == (zoho or {}).get("status")
