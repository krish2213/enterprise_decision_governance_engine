"""GET /api/access/proxy-info: owner only, masked, not logged, not cached."""

import logging

import pytest

from edge import access

CODE = "test-access-code-123"
XFF = "198.51.100.23, 192.0.2.9"


@pytest.fixture
def client(monkeypatch):
    import api

    monkeypatch.setenv("EDGE_ACCESS_CODE", CODE)
    monkeypatch.setenv("EDGE_TRUSTED_PROXIES", "1")
    monkeypatch.delenv("EDGE_ACCESS_MAX_FAILURES", raising=False)
    access.limiter.reset()
    yield api.app.test_client()
    access.limiter.reset()


def test_owner_gets_the_masked_chain(client, caplog):
    with caplog.at_level(logging.DEBUG):
        r = client.get(
            "/api/access/proxy-info",
            headers={"X-Edge-Access": CODE, "X-Forwarded-For": XFF, "User-Agent": "ua-secret"},
        )
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "no-store"
    body = r.get_json()
    assert body["entries"] == 2 and body["used"]["position"] == 2
    assert body["used"]["masked"] == "192.0.x.x"
    raw = r.get_data(as_text=True)
    for leak in ("198.51.100.23", "192.0.2.9", "ua-secret", CODE):
        assert leak not in raw
        assert leak not in caplog.text  # never logged


@pytest.mark.parametrize("headers", [{}, {"X-Edge-Access": "wrong-code-xyz"}])
def test_visitors_get_the_normal_401(client, headers):
    r = client.get("/api/access/proxy-info", headers={**headers, "X-Forwarded-For": XFF})
    assert r.status_code == 401
    assert r.get_json()["error"] == "Access code required for this action."
    assert "192.0" not in r.get_data(as_text=True)


def test_blocked_network_gets_retry_after(client, monkeypatch):
    monkeypatch.setenv("EDGE_ACCESS_MAX_FAILURES", "2")
    for _ in range(2):
        client.post("/api/access/verify", headers={"X-Edge-Access": "wrong-code-xyz"})
    r = client.post("/api/access/verify", headers={"X-Edge-Access": CODE})
    assert r.status_code == 429
    body = r.get_json()
    assert body["blocked"] is True and body["retry_after_seconds"] > 0
    assert r.headers["Retry-After"] == str(body["retry_after_seconds"])
    assert "wrong" not in body["error"].lower()
