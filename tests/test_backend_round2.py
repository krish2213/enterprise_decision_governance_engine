"""Backend fixes, round 2 (owner, 2026-12-26): Researcher needs whose match alone is
rejected, outreach claims tied to verified items, outreach fetched by run, and the search
cache's 24-hour expiry. Fakes only; no network, no LLM."""

from datetime import datetime, timedelta, timezone

import pytest

import edge.outreach as outreach

# ── 2. outreach claims come from verified items ────────────────────────────

MATRIX = {
    "services": [{"id": "S1", "statement": "Ready-to-deploy flame-grilled patties",
                  "quote": "We supply ready-to-deploy flame-grilled patties."}],
    "credentials": [{"id": "K1", "statement": "Halal", "kind": "held", "quote": "We hold Halal."},
                    {"id": "K2", "statement": "BRCGS", "kind": "planned", "quote": "BRCGS in 2027."}],
    "needs": [
        {"id": "N1", "statement": "Consistent quality across franchises", "kind": "stated_priority",
         "match": {"label": "Direct", "service_id": "S1"}},
        {"id": "N2", "statement": "Faster menu innovation", "kind": "stated_priority",
         "match": {"label": "Partial", "service_id": "S1"}},
        {"id": "N3", "statement": "A found need", "kind": "stated_priority", "unconfirmed": True,
         "match": {"label": "Direct", "service_id": "S1"}},
    ],
    "facts": [{"kind": "employees", "value": "34,248 employees"}],
    "requirements": [{"id": "R1", "statement": "Halal certification"}],
    "timing": {"signals": [{"statement": "Delivery through a retail partner", "date": "2026-12-19"}]},
}  # fmt: skip


def _evidence():
    return outreach.outreach_evidence(MATRIX, disputed={"N2"})


def test_the_evidence_lists_only_verified_items_with_ids():
    ev = _evidence()
    seller = {x["id"] for x in ev["seller"]}
    prospect = {x["id"] for x in ev["prospect"]}
    assert seller == {"S1", "K1"}  # a planned credential is not something the seller holds
    assert {"N1", "N2", "F1", "R1", "timing:0"} <= prospect and "N3" not in prospect
    assert ev["selling_points"] == [{"need": "N1", "service": "S1", "label": "Direct"}]
    assert ev["not_selling_points"] == [{"need": "N2", "service": "S1"}]


BODY = (
    "Keeping flame-grilled quality the same across every franchise is hard, and we supply "
    "ready-to-deploy flame-grilled patties built for exactly that."
)


def _email(body=BODY, based_on=("N1", "S1"), n=1):
    kinds = {1: "intro", 2: "follow_up", 3: "soft_close"}
    return {"subject": f"Franchise quality {n}", "body": body, "email_type": kinds[n],
            "email_number": n, "based_on": list(based_on)}  # fmt: skip


def draft(**email):
    dm = {"role_title": "Head of Quality", "role_rationale": "Owns franchise standards.",
          "emails": [_email(**email, n=1), _email(n=2), _email(n=3)]}  # fmt: skip
    return {
        "org_name": "Bramble", "principal_company_name": "P", "generated_at": "t",
        "outreach_strategy": "Lead with franchise quality; the patties are the angle.",
        "decision_makers": [dm, {**dm, "role_title": "Chief Operating Officer"}],
        "first_call_questions": [{"about": "Q1", "question": "Which markets first?"}],
    }  # fmt: skip


ITEMS = [{"id": "Q1", "text": "R1 (unknown): Halal certification"}]


def problems(d):
    return outreach.outreach_problems(d, ITEMS, _evidence())


def test_a_grounded_draft_has_no_problems():
    assert problems(draft()) == []


def test_every_email_names_known_items():
    assert any("no item ids" in p for p in problems(draft(based_on=())))
    assert any("unknown item id" in p and "S9" in p for p in problems(draft(based_on=("N1", "S9"))))


def test_a_disputed_match_is_not_a_selling_point():
    assert any("disputed match" in p for p in problems(draft(based_on=("N2", "S1"))))


@pytest.mark.parametrize(
    "sentence,why",
    [
        ("Could I send you a brief case study from a similar chain?", "offers"),
        ("We'd be glad to share some modular deployment strategies with your team.", "offers"),
        ("I know you have a busy pipeline, so I will keep this short.", "guesses"),
    ],
)
def test_run_3050f00f_phrases_are_rejected(sentence, why):
    d = draft(body=f"{BODY} {sentence}")
    assert any(why in p for p in problems(d)), problems(d)


def test_an_offer_the_seller_mentions_is_allowed():
    m = {**MATRIX, "services": [{"id": "S1", "statement": "Case study library and demos",
                                 "quote": "We share a case study library and run demos."}]}  # fmt: skip
    ev = outreach.outreach_evidence(m, disputed=set())
    d = draft(body=f"{BODY} Could I send you a case study?")
    assert outreach.outreach_problems(d, ITEMS, ev) == []


def test_the_note_claims_no_more_than_code_checks():
    assert "grounded" not in outreach.DRAFT_NOTE.casefold()
    assert "review every sentence" in outreach.DRAFT_NOTE.casefold()


# ── 3. outreach by run ──────────────────────────────────────────────────────


from tests.test_api import client  # noqa: E402,F401  (the API test client)


def test_outreach_is_fetched_by_run_not_by_the_companys_latest(client, repo):  # noqa: F811
    old = repo.create_run("Acme")
    repo.save_artifact(old, "outreach", {"outreach_strategy": "old run"})
    new = repo.create_run("Acme")
    repo.save_artifact(new, "outreach", {"outreach_strategy": "new run"})
    assert client.get(f"/api/runs/{old}/outreach").get_json()["outreach_strategy"] == "old run"
    assert client.get(f"/api/runs/{new}/outreach").get_json()["outreach_strategy"] == "new run"
    assert client.get("/api/runs/nope/outreach").status_code == 404


def test_the_pipeline_points_at_its_own_runs_outreach():
    import main

    out = main._build_pipeline_output(
        "Acme", {}, {"outcome": {"outcome": "Pursue"}}, {"decision_makers": []}, run_id="r1"
    )
    assert out["outreach"]["fetch_url"] == "/api/runs/r1/outreach"


# ── 4. the search cache expires after 24 hours ─────────────────────────────


class Http:
    def __init__(self):
        self.calls = 0

    def post(self, url, **kw):
        self.calls += 1
        n = self.calls

        class R:
            def json(self):
                return {"organic": [{"snippet": f"answer {n}"}]}

            def raise_for_status(self):
                pass

        return R()


def test_a_cached_search_older_than_24_hours_is_fetched_again(repo):
    from edge.search import SerperClient

    t0 = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)
    http = Http()

    def serper(at):
        return SerperClient(api_key="k", http=http, repo=repo, run_id=None, now=lambda: at)

    first = serper(t0).search("acme plans")
    same = serper(t0 + timedelta(hours=23)).search("acme plans")
    assert http.calls == 1 and same["organic"] == first["organic"]
    fresh = serper(t0 + timedelta(hours=25)).search("acme plans")
    assert http.calls == 2 and fresh["organic"][0]["snippet"] == "answer 2"
    again = serper(t0 + timedelta(hours=26)).search("acme plans")  # the refreshed copy
    assert http.calls == 2 and again["organic"][0]["snippet"] == "answer 2"


def test_the_crm_lead_uses_only_the_approved_runs_own_artifacts(repo):
    """Approving an older run while the company has a newer one: the lead is built from
    the approved run alone; no other run's artifact (outreach included) is read."""
    import edge.graph as graph

    old = repo.create_run("Acme")
    repo.save_artifact(old, "outcome", {"outcome": "Qualify Further", "rule": 4})
    repo.save_artifact(old, "report", {"suitability_statement": "old suitability"})
    new = repo.create_run("Acme")
    repo.save_artifact(new, "outreach", {"outreach_strategy": "NEWER RUN OUTREACH"})
    repo.save_artifact(new, "report", {"suitability_statement": "NEWER RUN REPORT"})
    read = []
    get = repo.get_artifact
    repo.get_artifact = lambda run_id, kind: read.append(run_id) or get(run_id, kind)
    lead = graph.build_lead(repo, old, "Acme")
    assert set(read) == {old} and lead.run_id == old
    assert "NEWER" not in str(lead)


# ── round 2b (owner, 2026-12-26): CRM mode, Researcher step times, run start times ──


@pytest.mark.parametrize("mode,shown", [(None, "off"), ("off", "off"), ("zoho", "zoho")])
def test_the_run_says_whether_approval_will_send_anything(client, repo, monkeypatch, mode, shown):  # noqa: F811
    if mode is None:
        monkeypatch.delenv("EDGE_CRM_MODE", raising=False)
    else:
        monkeypatch.setenv("EDGE_CRM_MODE", mode)
    run_id = repo.create_run("Acme")
    repo.set_public_sample(run_id, True)  # opened without the code below
    crm = client.get(f"/api/runs/{run_id}").get_json()["crm"]
    assert crm["mode"] == shown and crm["sends"] is (shown == "zoho")
    assert crm["message"]
    # visitors see it too: it says nothing secret
    client.environ_base.pop("HTTP_X_EDGE_ACCESS")
    assert client.get(f"/api/runs/{run_id}").get_json()["crm"]["mode"] == shown


def test_a_misconfigured_crm_mode_is_shown_as_an_error_not_as_off(client, repo, monkeypatch):  # noqa: F811
    monkeypatch.setenv("EDGE_CRM_MODE", "salesforce")
    crm = client.get(f"/api/runs/{repo.create_run('Acme')}").get_json()["crm"]
    assert crm["mode"] == "invalid" and crm["sends"] is False and "EDGE_CRM_MODE" in crm["message"]


def test_every_researcher_step_has_a_start_time_and_duration(repo):
    from tests import test_research as tr

    run_id = repo.create_run(tr.ORG)
    repo.add_source(run_id, "client_doc:c", "client_doc", tr.CLIENT_DOC)
    repo.add_source(run_id, "web_company_overview:o", "web_company_overview", tr.PUBLIC)
    ticks = iter(range(0, 10_000, 2))  # each clock read is 2 seconds later
    t0 = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)
    clock = [0.0]

    def mono():
        clock[0] = float(next(ticks))
        return clock[0]

    ask = tr.ScriptedAsk(tr.full_timing_turns(), [tr.CONFIRM_TIMING],
                         plan={"plan": [{"item": "timing", "why": "w", "queries": ["q"]}]})  # fmt: skip
    web = tr.FakeWeb(repo, run_id)
    r = tr.researcher(repo, run_id, ask, web, clock=mono)
    r._now = lambda: t0 + timedelta(seconds=clock[0])  # the wall clock, in step with it
    steps = r.run([tr.TIMING_ITEM])["steps"]
    assert [s["action"] for s in steps] == ["search", "search", "read_page", "finish"]
    starts = [datetime.fromisoformat(s["started_at"]) for s in steps]
    assert starts == sorted(starts) and starts[0] >= t0
    assert all(isinstance(s["duration_ms"], int) and s["duration_ms"] > 0 for s in steps)
    # the read's duration includes the check of what it read
    assert steps[2]["check"] and steps[2]["duration_ms"] > steps[1]["duration_ms"]


def test_the_runs_list_gives_each_runs_start_time(client, repo):  # noqa: F811
    run_id = repo.create_run("Acme")
    [row] = [r for r in client.get("/api/runs").get_json()["runs"] if r["run_id"] == run_id]
    assert row["started_at"] and row["started_at"] == repo.get_run(run_id)["created_at"]
