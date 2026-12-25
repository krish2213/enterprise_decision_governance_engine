"""Approve / reject endpoints over the real workflow with fake analysis and CRM."""

import pytest

from edge import graph
from tests.test_graph import Fakes


@pytest.fixture
def setup(repo, db_url, monkeypatch):
    import api

    fakes = Fakes(repo)
    wf = graph.Workflow(
        repo, graph.make_checkpointer(db_url), analyse=fakes.analyse, push_crm=fakes.crm
    )
    monkeypatch.setattr(api, "_workflow", lambda: wf)
    api.app.config["EDGE_REPO"] = repo
    api.app.config["TESTING"] = True
    run_id = repo.create_run("Acme")
    wf.start(run_id, "Acme", "P")
    monkeypatch.setenv("EDGE_ACCESS_CODE", "test-access-code-123")
    client = api.app.test_client()
    client.environ_base["HTTP_X_EDGE_ACCESS"] = "test-access-code-123"
    yield client, run_id, fakes
    api.app.config.pop("EDGE_REPO", None)
    graph.reset_checkpointers()


def test_waiting_run_shows_its_result_and_needs_a_decision(setup):
    client, run_id, _ = setup
    body = client.get(f"/api/runs/{run_id}").get_json()
    assert body["status"] == "awaiting_approval"
    assert body["awaiting_approval"] is True and body["is_complete"] is True
    assert body["pipeline_output"]["crm"]["status"] == "awaiting_approval"
    assert body["decision"] is None and body["audit"] == []


def test_approve_pushes_and_records_the_decision(setup):
    client, run_id, fakes = setup
    r = client.post(f"/api/runs/{run_id}/approve", json={"actor": "owner", "reason": "fit"})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["crm"]["status"] == "success"
    assert fakes.pushed == [run_id]
    body = client.get(f"/api/runs/{run_id}").get_json()
    assert body["status"] == "completed" and body["awaiting_approval"] is False
    assert body["decision"]["decision"] == "approve" and body["decision"]["actor"] == "owner"
    assert [a["event"] for a in body["audit"]] == ["approved", "crm_push"]


def test_reject_needs_a_reason_and_never_pushes(setup):
    client, run_id, fakes = setup
    r = client.post(f"/api/runs/{run_id}/reject", json={"actor": "owner"})
    assert r.status_code == 400 and "reason" in r.get_json()["error"]
    r = client.post(f"/api/runs/{run_id}/reject", json={"actor": "owner", "reason": "small"})
    assert r.status_code == 200
    assert fakes.pushed == []
    assert client.get(f"/api/runs/{run_id}").get_json()["status"] == "rejected"


def test_second_decision_conflicts(setup):
    client, run_id, _ = setup
    assert client.post(f"/api/runs/{run_id}/approve", json={"actor": "a"}).status_code == 200
    r = client.post(f"/api/runs/{run_id}/reject", json={"actor": "b", "reason": "no"})
    assert r.status_code == 409 and "not awaiting approval" in r.get_json()["error"]


def test_unknown_run_is_404(setup):
    client, _, _ = setup
    assert client.post("/api/runs/nope/approve", json={"actor": "a"}).status_code == 404


def test_approve_with_an_override_through_the_api(setup):
    client, run_id, fakes = setup
    repo = __import__("api").app.config["EDGE_REPO"]
    repo.save_artifact(run_id, "outcome", {"outcome": "Monitor", "rule": 5})
    r = client.post(
        f"/api/runs/{run_id}/approve",
        json={"actor": "owner", "override_outcome": "Pursue", "override_reason": "Tender open"},
    )
    assert r.status_code == 200, r.get_json()
    body = client.get(f"/api/runs/{run_id}").get_json()
    assert body["override"]["original"] == "Monitor" and body["override"]["outcome"] == "Pursue"
    assert body["decision"]["verdict"] == "Pursue"


def test_a_bad_override_is_a_400(setup):
    client, run_id, _ = setup
    repo = __import__("api").app.config["EDGE_REPO"]
    repo.save_artifact(run_id, "outcome", {"outcome": "Monitor", "rule": 5})
    r = client.post(
        f"/api/runs/{run_id}/approve", json={"actor": "owner", "override_outcome": "Pursue"}
    )
    assert r.status_code == 400 and "reason" in r.get_json()["error"]
    r = client.post(f"/api/runs/{run_id}/approve", json={"actor": "o", "override_outcome": 3})
    assert r.status_code == 400
