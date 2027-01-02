"""Runs are private by default; only runs the owner marks as public samples are shown to
visitors (owner, 2026-12-26). A private run looks exactly like a run that does not exist,
so its company name is never revealed. No network."""

import pytest

from edge import access
from tests.test_api_public import CODE, H, _finished_run, client  # noqa: F401

NOT_FOUND = {"error": "Run not found."}


def _public(client, run_id, on=True):  # noqa: F811
    return client.post(f"/api/runs/{run_id}/public", json={"public": on}, headers=H)


def _sample(client, repo):  # noqa: F811
    """A finished run with quotes, a decision, an override, an outreach and errors."""
    run_id = _finished_run(repo)
    need = {"id": "N1", "statement": "Costs", "source_id": "client_doc:abc",
            "quote": "rising commodity costs"}  # fmt: skip
    repo.save_artifact(run_id, "need_matrix", {"needs": [need]})
    repo.save_artifact(run_id, "outreach", {"outreach_strategy": "Lead with costs."})
    repo.save_artifact(
        run_id, "override", {"outcome": "Monitor", "reason": "r", "actor": "ana@example.com"}
    )
    repo.add_audit(
        run_id, "approved", "ana@example.com", {"self_declared_actor": "ana@example.com"}
    )
    return run_id


# ── 1. the setting: off by default, only the code changes it ──


def test_every_run_is_private_unless_marked(client, repo):  # noqa: F811
    run_id = _finished_run(repo)  # an existing run: no setting stored at all
    assert client.get(f"/api/runs/{run_id}", headers=H).get_json()["public_sample"] is False
    assert client.get("/api/runs", headers=H).get_json()["runs"][0]["public_sample"] is False


def test_only_the_code_can_turn_the_setting_on_or_off(client, repo):  # noqa: F811
    run_id = _finished_run(repo)
    r = client.post(f"/api/runs/{run_id}/public", json={"public": True})
    assert r.status_code == 401
    assert client.get(f"/api/runs/{run_id}").status_code == 404
    r = _public(client, run_id)
    assert r.status_code == 200 and r.get_json() == {"run_id": run_id, "public_sample": True}
    assert client.get(f"/api/runs/{run_id}").status_code == 200
    assert _public(client, run_id, on=False).get_json()["public_sample"] is False
    assert client.get(f"/api/runs/{run_id}").status_code == 404
    events = [a for a in repo.list_audit(run_id) if a["event"] == "visibility"]
    assert [e["detail"]["public_sample"] for e in events] == [True, False]


@pytest.mark.parametrize("body", [{}, {"public": "yes"}, {"public": 1}, None])
def test_the_setting_needs_a_true_or_false(client, repo, body):  # noqa: F811
    run_id = _finished_run(repo)
    r = client.post(f"/api/runs/{run_id}/public", json=body, headers=H)
    assert r.status_code == 400


def test_the_setting_on_an_unknown_run_is_404(client):  # noqa: F811
    assert _public(client, "nope").status_code == 404


# ── 2. visitors see public samples only; private looks like missing ──


def test_visitors_list_only_public_samples(client, repo):  # noqa: F811
    hidden = _finished_run(repo)
    shown = _finished_run(repo)
    _public(client, shown)
    rows = client.get("/api/runs").get_json()["runs"]
    assert [r["run_id"] for r in rows] == [shown]
    assert {r["run_id"] for r in client.get("/api/runs?by=run", headers=H).get_json()["runs"]} == {
        hidden,
        shown,
    }


def test_a_private_run_is_the_same_404_as_a_missing_one(client, repo):  # noqa: F811
    run_id = _finished_run(repo)
    for path in (f"/api/runs/{run_id}", f"/api/runs/{run_id}/progress"):
        private, missing = client.get(path), client.get(path.replace(run_id, "nope"))
        assert (private.status_code, private.get_json()) == (404, NOT_FOUND)
        assert (missing.status_code, missing.get_json()) == (404, NOT_FOUND)
        assert "Acme" not in private.get_data(as_text=True)


def test_status_by_company_hides_private_runs(client, repo):  # noqa: F811
    run_id = _finished_run(repo)
    private = client.get("/api/status/Acme").get_json()
    unknown = client.get("/api/status/Nobody").get_json()
    assert private == unknown and run_id not in str(private)
    _public(client, run_id)
    assert client.get("/api/status/Acme").get_json()["run_id"] == run_id
    newer = repo.create_run("Acme")  # private: visitors keep seeing the public one
    assert client.get("/api/status/Acme").get_json()["run_id"] == run_id
    assert client.get("/api/status/Acme", headers=H).get_json()["run_id"] == newer


def test_health_names_the_company_only_with_the_code(client, repo):  # noqa: F811
    run_id = repo.create_run("Secret Co")
    repo.update_run(run_id, status="running")
    visitor = client.get("/api/health").get_json()
    assert visitor["pipeline_running"] is True and visitor["current_org"] is None
    assert "Secret Co" not in str(visitor)
    assert client.get("/api/health", headers=H).get_json()["current_org"] == "Secret Co"


# ── 3. a public sample shows the full result, never personal or internal data ──


def test_a_public_sample_shows_quotes_but_never_the_email_drafts(client, repo):  # noqa: F811
    run_id = _sample(client, repo)
    _public(client, run_id)
    body = client.get(f"/api/runs/{run_id}").get_json()
    assert body["read_only"] is True and body["public_sample"] is True
    assert body["need_matrix"]["needs"][0]["quote"] == "rising commodity costs"
    assert body["evidence"]["verified"][0]["excerpt"]
    r = client.get(f"/api/runs/{run_id}/outreach")
    assert r.status_code == 401 and "Lead with costs." not in r.get_data(as_text=True)
    r = client.get(f"/api/runs/{run_id}/outreach", headers=H)
    assert r.status_code == 200 and r.get_json()["outreach_strategy"] == "Lead with costs."


def test_a_public_sample_hides_approver_emails_and_error_context(client, repo):  # noqa: F811
    run_id = _sample(client, repo)
    _public(client, run_id)
    body = client.get(f"/api/runs/{run_id}").get_json()
    text = str(body)
    assert "example.com" not in text and "C:/x" not in text
    assert body["override"]["outcome"] == "Monitor" and body["override"]["actor"] == "Approver"
    assert body["decision"]["actor"] == "Approver"
    assert {a["actor"] for a in body["audit"] if a["actor"]} <= {"Approver", "Zoho user (verified)"}
    assert all("context" not in e for e in body["errors"] + body["recovered_errors"])
    # the owner still sees everything
    assert "ana@example.com" in str(client.get(f"/api/runs/{run_id}", headers=H).get_json())


def test_no_endpoint_serves_whole_source_texts(client, repo):  # noqa: F811
    run_id = _sample(client, repo)
    _public(client, run_id)
    repo.add_source(run_id, "client_doc:z", "client_doc", "WHOLE UPLOADED FILE " * 50)
    for path in (f"/api/runs/{run_id}", f"/api/runs/{run_id}/outreach", "/api/runs"):
        assert "WHOLE UPLOADED FILE" not in client.get(path).get_data(as_text=True)


ACTIONS = [
    ("POST", "/approve", {"json": {"actor": "a"}}),
    ("POST", "/approve", {"json": {"actor": "a", "override_outcome": "Pursue", "override_reason": "r"}}),
    ("POST", "/reject", {"json": {"actor": "a", "reason": "r"}}),
    ("POST", "/crm/connect", {}),
    ("POST", "/public", {"json": {"public": False}}),
]  # fmt: skip


@pytest.mark.parametrize("method,suffix,kw", ACTIONS)
def test_visitors_can_never_act_on_a_public_sample(client, repo, method, suffix, kw):  # noqa: F811
    run_id = _sample(client, repo)
    repo.update_run(run_id, status="awaiting_approval")
    _public(client, run_id)
    before = repo.get_run(run_id)["status"]
    r = client.open(f"/api/runs/{run_id}{suffix}", method=method, **kw)
    assert r.status_code == 401 and r.get_json()["read_only"] is True
    assert repo.get_run(run_id)["status"] == before
    assert client.get(f"/api/runs/{run_id}").get_json()["public_sample"] is True
    r = client.open(url := "/api/run", method="POST", json={"org_name": "Acme"})
    assert r.status_code == 401, url


def test_the_wrong_code_counts_as_no_code(client, repo):  # noqa: F811
    run_id = _finished_run(repo)
    r = client.get(f"/api/runs/{run_id}", headers={access.HEADER: "wrong-code-xyz"})
    assert r.status_code == 404


def test_wrong_codes_on_read_routes_are_rate_limited(client, repo, monkeypatch):  # noqa: F811
    """Private runs must not be findable by guessing codes on a read route."""
    monkeypatch.setenv("EDGE_ACCESS_MAX_FAILURES", "2")
    run_id = _finished_run(repo)
    bad = {access.HEADER: "wrong-code-xyz"}
    for _ in range(2):
        assert client.get(f"/api/runs/{run_id}", headers=bad).status_code == 404
    # blocked now: even the right code is treated as a visitor's until the window passes
    assert client.get(f"/api/runs/{run_id}", headers=H).status_code == 404
    assert client.post("/api/access/verify", headers=H).status_code == 429
