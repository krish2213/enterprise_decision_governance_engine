"""Nobody waits longer than needed: few database calls, loading ahead, and a log line for
every slow request (owner, 2027-01-02, decision 0023)."""

import logging

import pytest
from sqlalchemy import event

import api
from edge import graph
from tests import report_samples

CODE = "test-access-code-123"
MOST = 25  # database calls for one answer, workflow checkpoints included


@pytest.fixture
def saved(repo, db_url, monkeypatch):
    """(client, repo, one waiting run, the statements sent to the database)."""
    artifacts = report_samples.artifacts()

    def analyse(org, principal, run_id, r):
        for kind, data in artifacts.items():
            r.save_artifact(run_id, kind, data)
        r.start_run(run_id)
        r.end_run(run_id, "awaiting_approval")

    saver = graph.make_checkpointer(db_url)
    flow = graph.Workflow(repo, saver, analyse=analyse, crm_login=True)
    monkeypatch.setenv("EDGE_ACCESS_CODE", CODE)
    monkeypatch.setenv("EDGE_CRM_MODE", "zoho")
    monkeypatch.setitem(api.app.config, "EDGE_REPO", repo)
    monkeypatch.setattr(api, "_workflow", lambda: flow)
    run_id = repo.create_run("Acme", "Ours")
    flow.start(run_id, "Acme", "Ours")
    sent: list[str] = []
    event.listen(repo.engine, "before_cursor_execute", lambda c, cu, sql, *a: sent.append(sql))
    trace = getattr(saver.conn, "set_trace_callback", None)  # SQLite: the checkpoints too
    if trace:
        trace(lambda q: None if q.startswith(("BEGIN", "COMMIT")) else sent.append(q))
    client = api.app.test_client()
    client.environ_base["HTTP_X_EDGE_ACCESS"] = CODE
    yield client, repo, run_id, sent
    graph.reset_checkpointers()


@pytest.mark.parametrize(
    "path,body",
    [
        ("", None),
        ("/approve", {"actor": "Sam"}),
        ("/approve", {"actor": "Sam", "override_outcome": "Monitor", "override_reason": "w"}),
        ("/reject", {"actor": "Sam", "reason": "w"}),
    ],
)
def test_a_run_and_a_decision_take_few_database_calls(saved, path, body):
    client, _repo, run_id, sent = saved
    url = f"/api/runs/{run_id}{path}"
    sent.clear()
    answer = client.post(url, json=body) if body else client.get(url)
    count = len(sent)
    assert answer.status_code == 200, answer.get_json()
    assert 0 < count <= MOST, f"{count} calls: {sent[:count]}"
    if body:  # the answer carries the updated analysis, the same as asking again
        again = client.get(f"/api/runs/{run_id}").get_json()
        assert answer.get_json()["run"] == again


def test_a_slow_request_is_logged_with_its_route_time_and_calls_only(saved, monkeypatch, caplog):
    client, _repo, run_id, _sent = saved
    with caplog.at_level(logging.WARNING, logger=api.request_logger.name):
        client.get(f"/api/runs/{run_id}?q=private")
        assert not [r for r in caplog.records if getattr(r, "event", "") == "slow_request"]
        monkeypatch.setattr(api, "SLOW_REQUEST_S", 0)
        client.get(f"/api/runs/{run_id}?q=private")
    [row] = [r for r in caplog.records if getattr(r, "event", "") == "slow_request"]
    assert row.route == "/api/runs/<run_id>" and row.db_calls > 0 and row.duration_ms >= 0
    assert run_id not in row.getMessage() and "private" not in str(row.__dict__)


def test_loading_ahead_never_stops_the_server(monkeypatch, caplog):
    def broken():
        raise RuntimeError("no database yet")

    monkeypatch.setattr(api, "_workflow", broken)
    with caplog.at_level(logging.ERROR):
        api.warm_up()
    assert "loading ahead did not work" in caplog.text


def test_a_decision_is_saved_whole_or_not_at_all(saved, monkeypatch):
    client, repo, run_id, _sent = saved

    def broken(*a, **kw):
        raise RuntimeError("the audit table is gone")

    import edge.repository as repository

    monkeypatch.setattr(repository, "AuditEntry", broken)
    with pytest.raises(RuntimeError):
        repo.record_decision(
            run_id, "approve", "Sam", override={"outcome": "Monitor"}, audit=("approved", {})
        )
    assert repo.get_decision(run_id) is None
    assert repo.get_artifact(run_id, "override") is None
