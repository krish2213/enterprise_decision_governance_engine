"""The sync through the API: approve, sign in, one background job, and every way it can end
(owner, 2027-01-02, decision 0023). Real workflow and database, a fake Zoho."""

import sqlite3
import threading
from urllib.parse import parse_qs, urlparse

import pytest

import edge.report
import edge.report_pdf
from edge import crm, graph, sync
from tests.fake_zoho import CODE, ENV, NO_ANSWER, TOKEN, Answer, FakeZoho, refused
from tests.test_crm import lead_of
from tests.test_graph import Fakes

ACCESS = "test-access-code-123"


@pytest.fixture
def setup(repo, db_url, monkeypatch, caplog):
    """(client, run id, the fake Zoho). Afterwards: every token was revoked and neither the
    token nor the sign-in code is in the log, the database or an answer."""
    import api

    caplog.set_level("DEBUG")
    flow = graph.Workflow(
        repo, graph.make_checkpointer(db_url), analyse=Fakes(repo).analyse, crm_login=True
    )
    zoho = FakeZoho()
    monkeypatch.setattr(api, "_workflow", lambda: flow)
    monkeypatch.setattr(api, "_zoho_oauth", lambda: crm.ZohoOAuth(env=ENV, http=zoho))
    monkeypatch.setattr(edge.report_pdf, "report_pdf", lambda repo, run: b"%PDF-made-up")
    monkeypatch.setenv("EDGE_CRM_MODE", "zoho")
    monkeypatch.setenv("EDGE_ACCESS_CODE", ACCESS)
    monkeypatch.setitem(api.app.config, "EDGE_REPO", repo)
    run_id = repo.create_run("Acme")
    flow.start(run_id, "Acme", "P")
    client = api.app.test_client()
    client.environ_base["HTTP_X_EDGE_ACCESS"] = ACCESS
    yield client, run_id, zoho
    _wait()
    tries = zoho.steps().count("revoke")
    assert len(zoho.revoked) == zoho.issued or tries >= 2 * zoho.issued
    assert not sync._busy
    answers = (
        client.get(f"/api/runs/{run_id}").text + client.get(f"/api/runs/{run_id}/crm/sync").text
    )
    for secret in (TOKEN, CODE, ENV["ZOHO_CLIENT_SECRET"]):
        assert secret not in caplog.text and secret not in answers
        if db_url.startswith("sqlite"):
            with sqlite3.connect(db_url.removeprefix("sqlite:///")) as db:
                assert secret not in "\n".join(db.iterdump())
    graph.reset_checkpointers()


def _wait():
    for t in threading.enumerate():
        if t.name == "zoho-sync":
            t.join(20)
            assert not t.is_alive()


def _approve(client, run_id):
    return client.post(f"/api/runs/{run_id}/approve", json={"actor": "owner"})


def _state(url):
    return parse_qs(urlparse(url).query)["state"][0]


def _link(client, run_id):
    return client.post(f"/api/runs/{run_id}/crm/connect").get_json()["authorize_url"]


def _callback(client, state, location="in", server="https://accounts.zoho.in", **extra):
    params = {"state": state, "code": CODE, "location": location, "accounts-server": server}
    return client.get("/api/crm/zoho/callback", query_string=params | extra)


def _sync(client, run_id, **extra):
    """Sign in and wait for the job. Returns (?crm=, what the page then gets)."""
    r = _callback(client, _state(_link(client, run_id)), **extra)
    path, result = r.headers["Location"].split("?crm=")
    assert r.status_code == 302 and path == f"/runs/{run_id}/decision"
    _wait()
    return result, client.get(f"/api/runs/{run_id}/crm/sync").get_json()


def _events(repo, run_id):
    return [e["event"] for e in repo.list_audit(run_id)]


def test_the_sign_in_link_is_asked_for_after_the_approval(setup):
    client, run_id, _ = setup
    assert client.post(f"/api/runs/{run_id}/crm/connect").status_code == 409
    body = _approve(client, run_id).get_json()
    assert body["crm"]["status"] == "awaiting_crm_login" and "authorize_url" not in body["crm"]
    assert urlparse(_link(client, run_id)).netloc == "accounts.zoho.in"
    assert client.post("/api/runs/nope/crm/connect").status_code == 404


# ── when it works ──
@pytest.mark.parametrize(
    "leads, did, lead_id",
    [
        ([], "created", "5725767000000123"),
        ([lead_of("Acme Holdings", "5")], "created", "5725767000000124"),  # a similar name only
        ([lead_of("acme", "7", Lead_Status="Contacted")], "updated", "7"),
        ([lead_of("Acme", "7", "2026-01-01T00:00:00+05:30"),
          lead_of("Acme", "8", "2026-02-01T00:00:00+05:30", Lead_Status="Contacted")], "updated", "8"),
    ],
)  # fmt: skip
def test_the_lead_then_the_report(setup, repo, leads, did, lead_id):
    client, run_id, zoho = setup
    zoho.leads = leads
    _approve(client, run_id)
    result, body = _sync(client, run_id)
    assert result == "started"
    assert body["sync"] == {"state": "done", "lead": did, "problem": None}
    run = body["run"]
    assert run["status"] == "completed" and run["final"]["crm"]["result"] == "sent"
    assert run["final"]["crm"]["lead"]["link"].endswith(f"?module=Leads&id={lead_id}")
    rows = {r["label"]: r["text"] for r in run["finished"]["rows"]}
    assert run["finished"]["sent"] and run["finished"]["title"] == "Acme is with your sales team"
    assert rows["Lead ID"] == lead_id and rows["Final report"] == "Attached to the lead"
    assert rows[f"{did.capitalize()} by"] == "Owner Name, owner@example.com"
    assert rows["Lead status"] == ("Contacted" if did == "updated" else "Pre-Qualified")
    assert bool(run["finished"]["line"]) == (did == "updated")
    [(attached_to, name)] = zoho.attachments
    assert attached_to == lead_id and name.startswith("Acme - edge report - ")
    assert zoho.steps()[-2:] == ["attach", "revoke"]
    audit = repo.list_audit(run_id)
    assert _events(repo, run_id) == ["approved", "crm_sync_started", "crm_push", "crm_report"]
    assert audit[2]["actor"] == "owner@example.com" and audit[2]["detail"]["action"] == did
    assert audit[3]["detail"] == {"status": "attached", "lead_id": lead_id, "token_revoked": True}


def test_what_is_shown_before_is_what_is_sent(setup):
    client, run_id, zoho = setup
    shown = _approve(client, run_id).get_json()["run"]["lead"]["fields"]
    _sync(client, run_id)
    assert zoho.sent("create")[0]["json"]["data"] == [shown]


def test_the_real_report_is_attached(setup, repo, monkeypatch):
    client, run_id, zoho = setup
    real = edge.report_pdf.draw(edge.report.data(repo, repo.get_run(run_id)))
    monkeypatch.setattr(edge.report_pdf, "report_pdf", lambda repo, run: real)
    _approve(client, run_id)
    _sync(client, run_id)
    assert zoho.sent("attach")[0]["files"]["file"][1] == real


# ── when it does not ──
@pytest.mark.parametrize(
    "step, fail, expected",
    [
        ("create", refused("not valid"), ("not valid", "INVALID_DATA", 400, False)),
        ("create", NO_ANSWER, (crm.NO_ANSWER, None, None, True)),
        ("search", Answer({"code": "X", "message": "no", "status": "error"}, 401), ("no", "X", 401, False)),
        ("create", ValueError(f"unexpected {TOKEN}"), ("edge could not finish this step.", None, None, False)),
    ],
)  # fmt: skip
def test_a_refused_lead_can_be_tried_again(setup, repo, step, fail, expected):
    client, run_id, zoho = setup
    _approve(client, run_id)
    zoho.fails[step] = fail
    result, body = _sync(client, run_id)
    problem = body["sync"]["problem"]
    assert result == "started" and body["sync"]["state"] == "lead_failed"
    assert body["sync"]["lead"] is None and problem["at"]
    assert (
        problem["message"],
        problem["code"],
        problem["http_status"],
        problem["no_answer"],
    ) == expected
    assert body["run"]["status"] == "approved" and not zoho.attachments
    assert repo.list_audit(run_id)[-1]["detail"]["token_revoked"] is True
    zoho.fails.clear()
    assert _sync(client, run_id)[1]["sync"]["state"] == "done" and len(zoho.leads) == 1


def test_no_answer_after_zoho_made_the_lead_gives_no_second_one(setup):
    client, run_id, zoho = setup
    _approve(client, run_id)
    create = zoho._create

    def made_but_silent(url, kw):
        import requests

        create(url, kw)
        raise requests.ReadTimeout("slow")

    zoho._create = made_but_silent
    assert _sync(client, run_id)[1]["sync"]["problem"]["no_answer"] is True
    _, body = _sync(client, run_id)
    assert body["sync"]["lead"] == "updated" and len(zoho.leads) == 1


@pytest.mark.parametrize("fail", [refused("too large", "FILE_SIZE"), NO_ANSWER])
def test_a_refused_report_can_be_attached_again(setup, repo, fail):
    client, run_id, zoho = setup
    _approve(client, run_id)
    zoho.fails["attach"] = fail
    _, body = _sync(client, run_id)
    assert body["sync"]["state"] == "report_failed" and body["sync"]["lead"] == "created"
    assert body["run"]["status"] == "completed"  # the lead is there
    assert body["run"]["finished"]["rows"][-1]["text"] == "Not attached"
    now = client.get(f"/api/runs/{run_id}").get_json()
    assert now["sync"]["state"] == "report_failed"
    assert now["lead"]["fields"]["Company"]  # the Sync page stays under the box
    zoho.fails.clear()
    zoho.calls.clear()
    _, body = _sync(client, run_id)
    assert zoho.steps() == ["token", "attach", "revoke"]  # a new sign-in, the report only
    assert body["sync"]["state"] == "done" and len(zoho.leads) == len(zoho.attachments) == 1
    assert body["run"]["lead"] is None
    assert client.post(f"/api/runs/{run_id}/crm/connect").status_code == 409


def test_finish_without_the_report(setup, repo):
    client, run_id, zoho = setup
    _approve(client, run_id)
    zoho.fails["attach"] = refused()
    _sync(client, run_id)
    assert client.post(f"/api/runs/{run_id}/crm/skip", json={}).status_code == 400
    run = client.post(f"/api/runs/{run_id}/crm/skip", json={"actor": "Priya"}).get_json()["run"]
    assert run["sync"]["state"] == "finished" and run["finished"]["sent"] is True
    last = repo.list_audit(run_id)[-1]
    assert (last["event"], last["actor"]) == ("crm_report_skipped", "Priya")
    assert client.post(f"/api/runs/{run_id}/crm/connect").status_code == 409
    assert client.post(f"/api/runs/{run_id}/crm/skip", json={"actor": "P"}).status_code == 409


@pytest.mark.parametrize(
    "extra, result",
    [
        ({"error": "access_denied"}, "cancelled"),
        ({"location": "us", "server": "https://accounts.zoho.com"}, "other_region"),
        ({"code": ""}, "missing_code"),
    ],
)
def test_a_sign_in_that_did_not_finish_sends_nothing(setup, repo, extra, result):
    client, run_id, zoho = setup
    _approve(client, run_id)
    got, body = _sync(client, run_id, **extra)
    assert got == result and not zoho.calls and body["sync"] is None
    assert body["run"]["status"] == "approved"
    last = repo.list_audit(run_id)[-1]
    assert (last["event"], last["detail"]) == ("crm_login_failed", {"reason": result})
    assert _sync(client, run_id)[1]["sync"]["state"] == "done"


def test_a_code_zoho_does_not_accept(setup):
    client, run_id, zoho = setup
    _approve(client, run_id)
    zoho.fails["token"] = Answer({"error": "invalid_code"})
    result, body = _sync(client, run_id)
    assert result == "no_access" and body["sync"]["state"] == "lead_failed"
    assert body["sync"]["problem"]["code"] == "invalid_code" and not zoho.leads


def test_an_expired_and_a_forged_sign_in(setup, repo):
    client, run_id, zoho = setup
    _approve(client, run_id)
    r = _callback(client, repo.create_oauth_state(run_id, ttl_seconds=-1))
    assert r.headers["Location"] == f"/runs/{run_id}/decision?crm=expired"
    assert repo.list_audit(run_id)[-1]["detail"] == {"reason": "expired"}
    assert _callback(client, "forged").headers["Location"] == "/?crm=invalid_state"
    assert not zoho.calls


def test_a_token_that_cannot_be_revoked_is_said_so(setup, repo):
    client, run_id, zoho = setup
    _approve(client, run_id)
    zoho.fails["revoke"] = NO_ANSWER
    assert _sync(client, run_id)[1]["sync"]["state"] == "done"
    assert repo.list_audit(run_id)[-1]["detail"]["token_revoked"] is False


# ── one at a time ──
def test_two_clicks_and_two_tabs_make_one_lead(setup):
    client, run_id, zoho = setup
    _approve(client, run_id)
    links = [_link(client, run_id), _link(client, run_id)]
    reached, go_on = zoho.stop_at("create")
    assert _callback(client, _state(links[0])).headers["Location"].endswith("?crm=started")
    assert reached.wait(20)
    # The second sign-in joins the job that is going on; its code is never used.
    assert _callback(client, _state(links[1])).headers["Location"].endswith("?crm=started")
    body = client.get(f"/api/runs/{run_id}/crm/sync").get_json()
    assert body == {"sync": {"state": "running", "lead": None, "problem": None}, "run": None}
    busy = client.post(f"/api/runs/{run_id}/crm/skip", json={"actor": "P"})
    assert busy.status_code == 409 and busy.get_json()["run"]["sync"]["state"] == "running"
    go_on.set()
    _wait()
    assert len(zoho.leads) == len(zoho.attachments) == zoho.issued == 1
    # A used link, and a fresh one after the end, start nothing more.
    assert _callback(client, _state(links[0])).headers["Location"] == "/?crm=invalid_state"


def test_a_late_sign_in_after_the_end_starts_nothing(setup):
    client, run_id, zoho = setup
    _approve(client, run_id)
    late = _link(client, run_id)
    _sync(client, run_id)
    r = _callback(client, _state(late))
    assert r.headers["Location"].endswith("?crm=not_waiting") and zoho.issued == 1


def test_the_page_sees_each_step(setup):
    client, run_id, zoho = setup
    _approve(client, run_id)
    reached, go_on = zoho.stop_at("attach")
    _callback(client, _state(_link(client, run_id)))
    assert reached.wait(20)
    now = client.get(f"/api/runs/{run_id}/crm/sync").get_json()
    assert now["sync"] == {"state": "running", "lead": "created", "problem": None}
    go_on.set()


# ── a restart in the middle ──
def test_a_restart_before_the_lead_was_saved(setup, repo):
    client, run_id, zoho = setup
    _approve(client, run_id)
    repo.save_artifact(run_id, sync.KIND, {"state": "running", "problem": None})
    state = client.get(f"/api/runs/{run_id}").get_json()["sync"]
    assert state["state"] == "lead_failed" and state["problem"]["message"] == sync.STOPPED
    assert _sync(client, run_id)[1]["sync"]["state"] == "done"


def test_a_restart_after_the_lead_was_saved(setup, repo):
    import api

    client, run_id, zoho = setup
    _approve(client, run_id)
    zoho.leads = [lead_of("Acme", "7")]
    saved = crm.ZohoCrm(TOKEN, zoho.api_domain, http=zoho).sync(
        graph.build_lead(repo, run_id, "Acme")
    )
    repo.save_artifact(run_id, "zoho", saved)
    repo.save_artifact(run_id, sync.KIND, {"state": "running", "problem": None})
    zoho.calls.clear()
    assert api._workflow().settle() == 1 and repo.get_run(run_id)["status"] == "completed"
    assert client.get(f"/api/runs/{run_id}").get_json()["sync"]["state"] == "report_failed"
    _, body = _sync(client, run_id)
    assert zoho.steps() == ["token", "attach", "revoke"] and body["sync"]["state"] == "done"


# ── who may reach Zoho ──
def test_an_outcome_that_is_not_synced_is_refused_at_every_step(setup, repo):
    client, run_id, zoho = setup
    _approve(client, run_id)
    late = _link(client, run_id)
    repo.save_artifact(run_id, "override", {"outcome": "Monitor", "reason": "made up"})
    assert client.post(f"/api/runs/{run_id}/crm/connect").status_code == 409
    assert client.get(f"/api/runs/{run_id}/crm/preview").status_code == 409
    assert _callback(client, _state(late)).headers["Location"].endswith("?crm=not_waiting")
    assert not zoho.calls


def test_visitors_get_nothing_of_the_sync(setup, repo):
    import api

    client, run_id, zoho = setup
    _approve(client, run_id)
    zoho.fails["create"] = refused("PRIVATE WORDS OF ZOHO")
    _sync(client, run_id)
    repo.set_public_sample(run_id, True)
    visitor = api.app.test_client()
    assert visitor.get(f"/api/runs/{run_id}/crm/sync").status_code in (401, 403)
    r = visitor.get(f"/api/runs/{run_id}")
    assert r.get_json()["sync"] is None and "PRIVATE WORDS" not in r.text
