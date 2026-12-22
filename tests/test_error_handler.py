import logging
import os

import error_handler


def test_log_error_persists_to_run_and_logs(repo, monkeypatch, caplog):
    monkeypatch.setattr(error_handler, "_repository", lambda: repo)
    run_id = repo.create_run("Acme")
    with caplog.at_level(logging.ERROR, logger="edge"):
        entry = error_handler.log_error("stage_x", "agent_y", ValueError("bad"), {"run_id": run_id})
    assert entry["error_message"] == "bad"
    errors = repo.list_errors(run_id)
    assert len(errors) == 1 and errors[0]["stage"] == "stage_x"
    assert any("stage_x" in r.getMessage() for r in caplog.records)


def test_log_error_uses_context_var_run_id(repo, monkeypatch):
    monkeypatch.setattr(error_handler, "_repository", lambda: repo)
    run_id = repo.create_run("Acme")
    token = error_handler.current_run_id.set(run_id)
    try:
        error_handler.log_error("s", "a", RuntimeError("x"))
    finally:
        error_handler.current_run_id.reset(token)
    assert len(repo.list_errors(run_id)) == 1


def test_persistence_failure_is_logged_not_swallowed(monkeypatch, caplog):
    def broken():
        raise RuntimeError("db unavailable")

    monkeypatch.setattr(error_handler, "_repository", broken)
    with caplog.at_level(logging.ERROR, logger="edge"):
        error_handler.log_error("s", "a", RuntimeError("x"))
    assert any("could not persist" in r.getMessage() for r in caplog.records)


def test_no_error_log_json_written(tmp_path, monkeypatch, repo):
    monkeypatch.setattr(error_handler, "_repository", lambda: repo)
    monkeypatch.chdir(tmp_path)
    error_handler.log_error("s", "a", RuntimeError("x"))
    assert not hasattr(error_handler, "ERROR_LOG")
    assert not os.path.exists(os.path.join(error_handler._BASE_DIR, "error_log.json.lock"))


def test_resolve_errors_by_run(repo, monkeypatch):
    monkeypatch.setattr(error_handler, "_repository", lambda: repo)
    run_id = repo.create_run("Acme")
    error_handler.log_error("s", "a", RuntimeError("x"), {"run_id": run_id})
    assert error_handler.resolve_errors(run_id) == 1


def test_data_collection_errors_are_never_marked_recovered(repo, monkeypatch):
    """A failed search, news or document lookup is not retried: the run ends without
    that evidence, so the error must stay visible (hard rule 9; E1 run 7177ec4f)."""
    monkeypatch.setattr(error_handler, "_repository", lambda: repo)
    run_id = repo.create_run("Acme")
    for stage in ("search", "news", "rag", "llm"):
        error_handler.log_error(stage, "a", RuntimeError("x"), {"run_id": run_id})
    assert error_handler.resolve_errors(run_id) == 1
    open_stages = {e["stage"] for e in repo.list_errors(run_id) if not e["resolved"]}
    assert open_stages == {"search", "news", "rag"}


def test_partial_report_points_to_run_errors():
    p = error_handler.build_partial_report("Acme", {}, RuntimeError("x"), "stage1")
    assert "error_log.json" not in p["message"]
    assert p["status"] == "partial"
