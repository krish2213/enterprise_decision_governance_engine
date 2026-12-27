"""Zoho login flow through the API: approve -> authorize URL -> callback -> push.
Real workflow and database; fake analysis and fake Zoho HTTP."""

from urllib.parse import parse_qs, urlparse

import pytest

from edge import crm, graph
from tests.test_crm import ENV, TOKEN, FakeHttp
from tests.test_graph import Fakes


@pytest.fixture
def setup(repo, db_url, monkeypatch):
    import api

    fakes = Fakes(repo)
    wf = graph.Workflow(
        repo, graph.make_checkpointer(db_url), analyse=fakes.analyse, crm_login=True
    )
    http = FakeHttp()
    monkeypatch.setattr(api, "_workflow", lambda: wf)
    monkeypatch.setattr(api, "_zoho_oauth", lambda: crm.ZohoOAuth(env=ENV, http=http))
    api.app.config["EDGE_REPO"] = repo
    api.app.config["TESTING"] = True
    run_id = repo.create_run("Acme")
    wf.start(run_id, "Acme", "P")
    monkeypatch.setenv("EDGE_ACCESS_CODE", "test-access-code-123")
    client = api.app.test_client()
    client.environ_base["HTTP_X_EDGE_ACCESS"] = "test-access-code-123"
    yield client, run_id, http
    api.app.config.pop("EDGE_REPO", None)
    graph.reset_checkpointers()


def _state(url):
    return parse_qs(urlparse(url).query)["state"][0]


def _callback(client, state, location="in", server="https://accounts.zoho.in", **extra):
    params = {"state": state, "code": "CODE", "location": location, "accounts-server": server}
    params.update(extra)
    return client.get("/api/crm/zoho/callback", query_string=params)


def test_approve_returns_a_zoho_login_link(setup):
    client, run_id, _ = setup
    r = client.post(f"/api/runs/{run_id}/approve", json={"actor": "owner"})
    body = r.get_json()
    assert r.status_code == 200 and body["crm"]["status"] == "awaiting_crm_login"
    assert urlparse(body["crm"]["authorize_url"]).netloc == "accounts.zoho.in"
    assert client.get(f"/api/runs/{run_id}").get_json()["status"] == "approved"


def test_callback_pushes_revokes_and_redirects_to_the_run(setup, repo):
    client, run_id, http = setup
    url = client.post(f"/api/runs/{run_id}/approve", json={"actor": "owner"}).get_json()["crm"][
        "authorize_url"
    ]
    r = _callback(client, _state(url))
    assert r.status_code == 302 and r.headers["Location"] == f"/runs/{run_id}/decision?crm=pushed"
    assert TOKEN not in r.get_data(as_text=True)
    body = client.get(f"/api/runs/{run_id}").get_json()
    assert body["status"] == "completed"
    assert body["pipeline_output"]["crm"]["status"] == "success"
    push = body["audit"][-1]
    assert push["event"] == "crm_push" and push["actor"] == "owner@example.com"
    assert http.urls("/token/revoke")
    assert TOKEN not in str(body)
    # the state is single-use
    again = _callback(client, _state(url))
    assert again.headers["Location"] == "/?crm=invalid_state"


def test_unknown_state_is_refused_without_touching_zoho(setup):
    client, run_id, http = setup
    client.post(f"/api/runs/{run_id}/approve", json={"actor": "owner"})
    r = _callback(client, "forged-state")
    assert r.status_code == 302 and r.headers["Location"] == "/?crm=invalid_state"
    assert not http.calls


def test_non_india_login_is_refused_and_the_run_keeps_waiting(setup, repo):
    client, run_id, http = setup
    url = client.post(f"/api/runs/{run_id}/approve", json={"actor": "owner"}).get_json()["crm"][
        "authorize_url"
    ]
    r = _callback(client, _state(url), location="us", server="https://accounts.zoho.com")
    assert r.headers["Location"] == f"/runs/{run_id}/decision?crm=india_only"
    assert not http.calls  # the code was never exchanged
    assert repo.get_run(run_id)["status"] == "approved"
    assert repo.list_audit(run_id)[-1]["event"] == "crm_login_failed"
    # a fresh link can be requested and used
    r = client.post(f"/api/runs/{run_id}/crm/connect")
    assert r.status_code == 200
    ok = _callback(client, _state(r.get_json()["authorize_url"]))
    assert ok.headers["Location"] == f"/runs/{run_id}/decision?crm=pushed"


def test_cancelled_login_keeps_the_run_waiting(setup, repo):
    client, run_id, http = setup
    url = client.post(f"/api/runs/{run_id}/approve", json={"actor": "owner"}).get_json()["crm"][
        "authorize_url"
    ]
    r = client.get(
        "/api/crm/zoho/callback", query_string={"state": _state(url), "error": "access_denied"}
    )
    assert r.headers["Location"] == f"/runs/{run_id}/decision?crm=cancelled"
    assert repo.get_run(run_id)["status"] == "approved" and not http.calls


def test_failed_push_redirects_as_failed_and_can_be_retried(setup, repo):
    client, run_id, http = setup
    http.upsert_status = 500
    url = client.post(f"/api/runs/{run_id}/approve", json={"actor": "owner"}).get_json()["crm"][
        "authorize_url"
    ]
    r = _callback(client, _state(url))
    assert r.headers["Location"] == f"/runs/{run_id}/decision?crm=failed"
    assert repo.get_run(run_id)["status"] == "approved"
    assert http.urls("/token/revoke")
    http.upsert_status = 200
    url = client.post(f"/api/runs/{run_id}/crm/connect").get_json()["authorize_url"]
    assert (
        _callback(client, _state(url)).headers["Location"] == f"/runs/{run_id}/decision?crm=pushed"
    )


def test_connect_refused_when_the_run_is_not_waiting(setup):
    client, run_id, _ = setup
    assert client.post(f"/api/runs/{run_id}/crm/connect").status_code == 409
    assert client.post("/api/runs/nope/crm/connect").status_code == 404
