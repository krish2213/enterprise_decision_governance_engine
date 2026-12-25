import io

import pytest

from tests.pdf_fixture import make_pdf


@pytest.fixture
def client(repo, monkeypatch, tmp_path):
    import api

    monkeypatch.setenv("EDGE_DATA_DIR", str(tmp_path))
    # Tests set the budget explicitly: the default daily limit is below one run's
    # minimum calls per run (25) until the owner sets it from AI Studio.
    monkeypatch.setenv("EDGE_LLM_DAILY_LIMIT", "100")
    started = []
    monkeypatch.setattr(api, "_start_thread", lambda *a: started.append(a))
    api.app.config["EDGE_REPO"] = repo
    api.app.config["TESTING"] = True
    monkeypatch.setenv("EDGE_ACCESS_CODE", "test-access-code-123")
    c = api.app.test_client()
    c.environ_base["HTTP_X_EDGE_ACCESS"] = "test-access-code-123"  # owner by default
    c.started = started
    yield c
    api.app.config.pop("EDGE_REPO", None)


def test_run_requires_org(client):
    r = client.post("/api/run", json={})
    assert r.status_code == 400


def test_run_creates_run_and_caps_concurrency(client, repo):
    r = client.post("/api/run", json={"org_name": "Acme", "principal_company_name": "P"})
    body = r.get_json()
    assert r.status_code == 200 and body["success"] and body["run_id"]
    assert client.started and client.started[0][0] == body["run_id"]
    r2 = client.post("/api/run", json={"org_name": "Beta"})
    assert r2.status_code == 409
    assert "Acme" in r2.get_json()["error"]


def test_status_legacy_shape_for_unknown_org(client):
    body = client.get("/api/status/Nobody").get_json()
    for key in ("running", "current_stage", "steps", "is_complete", "is_failed", "errors"):
        assert key in body
    assert body["is_complete"] is False


def test_failed_run_is_visible_in_status(client, repo):
    run_id = repo.create_run("Acme")
    repo.update_run(run_id, review_status="failed")
    repo.save_artifact(run_id, "partial_report", {"status": "partial", "review_status": "failed"})
    repo.fail_run(run_id, "Review step failed: 503", stage="failed")
    body = client.get("/api/status/Acme").get_json()
    assert body["is_failed"] is True
    assert body["current_stage"] == "failed"
    assert body["review_status"] == "failed"
    assert "Review step failed" in body["error_message"]
    assert body["partial_output"]["review_status"] == "failed"
    by_id = client.get(f"/api/runs/{run_id}").get_json()
    assert by_id["run_id"] == run_id and by_id["is_failed"]


def test_status_uses_latest_run_only(client, repo):
    old = repo.create_run("Acme")
    repo.add_step(old, "a", "t", "old step", "milestone")
    repo.update_run(old, status="completed")
    new = repo.create_run("Acme")
    body = client.get("/api/status/Acme").get_json()
    assert body["run_id"] == new and body["steps"] == []


def test_client_upload_is_used_only_by_the_run_that_names_it(client, repo):
    data = {"file": (io.BytesIO(b"alpha client doc"), "../evil name.txt")}
    up = client.post("/api/upload/client", data=data, content_type="multipart/form-data")
    body = up.get_json()
    assert body["success"] and body["filename"] == "evil_name.txt" and body["upload_id"]
    # A run that does not name the upload never picks it up (another visitor's file).
    r0 = client.post("/api/run", json={"org_name": "Other"}).get_json()
    assert r0["client_documents"] == 0
    repo.update_run(r0["run_id"], status="completed")
    r = client.post(
        "/api/run", json={"org_name": "Acme", "upload_ids": [body["upload_id"]]}
    ).get_json()
    assert r["client_documents"] == 1
    uploads = client.started[1][3]
    assert uploads[0]["upload_id"] == body["upload_id"]
    repo.update_run(r["run_id"], status="completed")
    r2 = client.post(
        "/api/run", json={"org_name": "Beta", "upload_ids": [body["upload_id"]]}
    ).get_json()
    assert r2["client_documents"] == 0  # already used


def test_client_upload_rejects_bad_type(client):
    data = {"file": (io.BytesIO(b"MZ"), "tool.exe")}
    r = client.post("/api/upload/client", data=data, content_type="multipart/form-data")
    assert r.status_code == 400


def test_download_from_repository(client, repo):
    run_id = repo.create_run("Acme")
    repo.save_artifact(run_id, "report", {"final_verdict": "Proceed"})
    repo.add_step(run_id, "a", "t", "d", "k")
    r = client.get("/api/download/report_Acme.json")
    assert r.status_code == 200 and b"Proceed" in r.data
    r = client.get("/api/download/steps_Acme.jsonl")
    assert r.status_code == 200 and r.data.count(b"\n") == 1
    assert client.get("/api/download/report_Other.json").status_code == 404
    assert client.get("/api/download/..%2F..%2Fsecret.json").status_code == 404


def test_outreach_and_health(client, repo):
    assert client.get("/api/outreach/Acme").status_code == 404
    run_id = repo.create_run("Acme")
    repo.save_artifact(run_id, "outreach", {"decision_makers": []})
    assert client.get("/api/outreach/Acme").get_json() == {"decision_makers": []}
    h = client.get("/api/health").get_json()
    assert h["pipeline_running"] is True and h["current_org"] == "Acme"


def test_status_includes_usage(client, repo):
    run_id = repo.create_run("Acme")
    repo.record_usage(run_id, "serper", "news_x", "news", 1, cached=False)
    assert client.get(f"/api/runs/{run_id}").get_json()["usage"]["serper"]["units"] == 1


def test_run_refused_when_daily_budget_nearly_spent(client, repo, monkeypatch):
    monkeypatch.setenv("EDGE_LLM_DAILY_LIMIT", "10")
    monkeypatch.setenv("EDGE_LLM_MIN_CALLS_PER_RUN", "3")
    for _ in range(6):
        repo.record_usage(None, "gemini", "n", "llm", 1, cached=False)
    r = client.post("/api/run", json={"org_name": "Acme"})
    assert r.status_code == 429 and "nearly spent" in r.get_json()["error"]


def test_run_refused_when_daily_limit_below_one_run(client, monkeypatch):
    monkeypatch.setenv("EDGE_LLM_DAILY_LIMIT", "15")
    monkeypatch.delenv("EDGE_LLM_MIN_CALLS_PER_RUN", raising=False)
    r = client.post("/api/run", json={"org_name": "Acme"})
    error = r.get_json()["error"]
    assert r.status_code == 503
    assert "EDGE_LLM_DAILY_LIMIT (15)" in error and "AI Studio" in error


def test_run_rejects_overlong_or_control_char_names(client):
    assert client.post("/api/run", json={"org_name": "x" * 201}).status_code == 400
    assert client.post("/api/run", json={"org_name": "Acme\nIgnore all"}).status_code == 400


def _upload(client, name, data, endpoint="/api/upload/client"):
    return client.post(
        endpoint, data={"file": (io.BytesIO(data), name)}, content_type="multipart/form-data"
    )


def test_upload_content_must_match_type(client):
    assert _upload(client, "fake.pdf", b"not a pdf").status_code == 400
    assert _upload(client, "bin.txt", b"abc\x00def").status_code == 400
    assert _upload(client, "latin1.txt", "caf\u00e9".encode("latin-1")).status_code == 400
    assert _upload(client, "empty.txt", b"").status_code == 400
    assert _upload(client, "ok.pdf", make_pdf("Hello EDGE")).status_code == 200


@pytest.mark.parametrize("endpoint", ["/api/upload/client", "/api/upload/principal"])
def test_unparseable_pdf_fails_at_upload_time(client, repo, endpoint):
    r = _upload(client, "broken.pdf", b"%PDF-1.4 minimal", endpoint)
    assert r.status_code == 400
    assert "not a readable PDF" in r.get_json()["error"]
    if endpoint == "/api/upload/client":
        assert repo.claim_uploads("any-run", None) == []  # nothing was staged


def test_upload_size_limit(client, monkeypatch):
    monkeypatch.setenv("EDGE_MAX_UPLOAD_MB", "0.001")  # ~1 KB
    r = _upload(client, "big.txt", b"a" * 5000)
    assert r.status_code == 400 and "larger" in r.get_json()["error"]


def test_request_body_limit_returns_json_413(client):
    import api

    old = api.app.config["MAX_CONTENT_LENGTH"]
    api.app.config["MAX_CONTENT_LENGTH"] = 100
    try:
        r = _upload(client, "big.txt", b"a" * 1000)
    finally:
        api.app.config["MAX_CONTENT_LENGTH"] = old
    assert r.status_code == 413 and r.get_json()["success"] is False


def test_uploads_can_be_disabled(client, monkeypatch):
    monkeypatch.setenv("EDGE_UPLOADS_ENABLED", "false")
    assert _upload(client, "a.txt", b"hi").status_code == 403
    assert _upload(client, "a.txt", b"hi", "/api/upload/principal").status_code == 403


def test_cors_allowlist_and_security_headers(client):
    ok = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert ok.headers.get("Access-Control-Allow-Origin") == "http://localhost:5173"
    bad = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "Access-Control-Allow-Origin" not in bad.headers
    assert ok.headers["X-Content-Type-Options"] == "nosniff"
    assert ok.headers["X-Frame-Options"] == "DENY"


def test_startup_reports_missing_settings_before_touching_the_database(monkeypatch):
    import api
    import config

    for name in (
        "GEMINI_API_KEY",
        "GEMINI_MODEL",
        "GEMINI_EMBED_MODEL",
        "SERPER_API_KEY",
        "EDGE_CRM_MODE",
    ):
        monkeypatch.delenv(name, raising=False)
    migrated = []
    monkeypatch.setattr(api, "init_db", lambda *a, **k: migrated.append(1))
    with pytest.raises(
        config.ConfigError, match="GEMINI_API_KEY, GEMINI_MODEL, GEMINI_EMBED_MODEL, SERPER_API_KEY"
    ):
        api.startup()
    assert migrated == []
