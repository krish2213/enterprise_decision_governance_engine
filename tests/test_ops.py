import json
import logging

from edge.logging_setup import JsonFormatter, redact, request_id_var


def _record(msg, **extra):
    r = logging.LogRecord("edge", logging.INFO, __file__, 1, msg, None, None)
    for k, v in extra.items():
        setattr(r, k, v)
    return r


def test_json_formatter_fields_and_request_id():
    token = request_id_var.set("req-123")
    try:
        line = JsonFormatter().format(_record("hello", run_id="r1", event="x"))
    finally:
        request_id_var.reset(token)
    d = json.loads(line)
    assert d["msg"] == "hello" and d["level"] == "INFO" and d["logger"] == "edge"
    assert d["request_id"] == "req-123" and d["run_id"] == "r1" and d["event"] == "x"
    assert "ts" in d


def test_formatter_includes_exception():
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        r = _record("failed")
        r.exc_info = sys.exc_info()
    d = json.loads(JsonFormatter().format(r))
    assert "ValueError: boom" in d["exc"]


def test_redaction_of_key_like_values():
    s = redact(
        "key=AIza" + "A" * 35 + " auth: Zoho-oauthtoken abc.def Bearer xyz123 "
        "api_key=supersecret X-API-KEY: k123"
    )
    assert "AIza" not in s and "abc.def" not in s and "xyz123" not in s
    assert "supersecret" not in s and "k123" not in s
    assert s.count("[REDACTED]") >= 4


def test_formatter_redacts_message():
    d = json.loads(JsonFormatter().format(_record("calling with api_key=topsecret")))
    assert "topsecret" not in d["msg"]


def test_healthz_version_and_request_id(repo, monkeypatch):
    import api
    import edge

    api.app.config["EDGE_REPO"] = repo
    try:
        c = api.app.test_client()
        h = c.get("/healthz")
        assert h.status_code == 200 and h.get_json() == {"status": "ok", "database": "ok"}
        assert len(h.headers["X-Request-ID"]) == 32
        monkeypatch.setenv("EDGE_GIT_SHA", "abc1234")
        v = c.get("/api/version").get_json()
        assert v == {"version": edge.__version__, "git_sha": "abc1234"}
        r = c.get("/healthz", headers={"X-Request-ID": "client-supplied-1"})
        assert r.headers["X-Request-ID"] == "client-supplied-1"
        bad = c.get("/healthz", headers={"X-Request-ID": "bad id; with space"})
        assert bad.headers["X-Request-ID"] != "bad id; with space"
    finally:
        api.app.config.pop("EDGE_REPO", None)


def test_healthz_reports_database_failure(monkeypatch):
    import api

    class Broken:
        class engine:
            @staticmethod
            def connect():
                raise RuntimeError("db down")

    api.app.config["EDGE_REPO"] = Broken()
    try:
        r = api.app.test_client().get("/healthz")
        assert r.status_code == 503 and r.get_json()["database"] == "error"
    finally:
        api.app.config.pop("EDGE_REPO", None)


def test_request_is_logged_as_json(repo, caplog):
    import api

    api.app.config["EDGE_REPO"] = repo
    try:
        with caplog.at_level(logging.INFO, logger="edge.request"):
            api.app.test_client().get("/api/version")
    finally:
        api.app.config.pop("EDGE_REPO", None)
    recs = [r for r in caplog.records if r.name == "edge.request"]
    assert recs and recs[-1].status == 200 and recs[-1].path == "/api/version"


def test_version_matches_pyproject():
    import pathlib
    import re

    import edge

    text = (pathlib.Path(__file__).resolve().parent.parent / "pyproject.toml").read_text()
    assert re.search(r'^version = "([^"]+)"', text, re.M).group(1) == edge.__version__


def test_version_reads_renders_commit_when_edge_git_sha_is_unset(repo, monkeypatch):
    """Live check 2026-12-26: /api/version showed git_sha None on Render."""
    import api

    monkeypatch.delenv("EDGE_GIT_SHA", raising=False)
    monkeypatch.setenv("RENDER_GIT_COMMIT", "e2fc373683daf11b3405012d65278810d9c51205")
    api.app.config["EDGE_REPO"] = repo
    try:
        v = api.app.test_client().get("/api/version").get_json()
        assert v["git_sha"] == "e2fc373683daf11b3405012d65278810d9c51205"
        monkeypatch.setenv("EDGE_GIT_SHA", "abc1234")  # an explicit value still wins
        assert api.app.test_client().get("/api/version").get_json()["git_sha"] == "abc1234"
    finally:
        api.app.config.pop("EDGE_REPO", None)
