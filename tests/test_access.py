"""Access code and wrong-code limiter (no Flask routes here)."""

from types import SimpleNamespace

import pytest

from edge import access

CODE = "correct-horse-battery"


def req(code=None, ip="1.2.3.4", xff=None):
    headers = {}
    if code is not None:
        headers[access.HEADER] = code
    if xff:
        headers["X-Forwarded-For"] = xff
    return SimpleNamespace(headers=headers, remote_addr=ip)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("EDGE_ACCESS_CODE", CODE)
    monkeypatch.delenv("EDGE_ACCESS_MAX_FAILURES", raising=False)
    monkeypatch.delenv("EDGE_TRUSTED_PROXIES", raising=False)
    access.limiter.reset()
    yield
    access.limiter.reset()


def test_right_code_passes_and_wrong_or_missing_is_refused():
    assert access.check(req(CODE)) is None
    assert access.check(req(" " + CODE + " ")) is None
    body, status = access.check(req("wrong"))
    assert status == 401 and body["read_only"] is True
    assert access.check(req())[1] == 401


@pytest.mark.parametrize("value", [None, "", "short-code"])
def test_no_or_short_configured_code_refuses_everything(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("EDGE_ACCESS_CODE", raising=False)
    else:
        monkeypatch.setenv("EDGE_ACCESS_CODE", value)
    body, status = access.check(req(value or "anything"))
    assert status == 503 and "no access code" in body["error"]


def test_wrong_codes_lock_out_the_ip_but_not_others(monkeypatch):
    monkeypatch.setenv("EDGE_ACCESS_MAX_FAILURES", "3")
    for _ in range(3):
        assert access.check(req("wrong"))[1] == 401
    assert access.check(req(CODE))[1] == 429  # even the right code, until the window passes
    assert access.check(req(CODE, ip="5.6.7.8")) is None


def test_missing_code_does_not_count_as_a_failure(monkeypatch):
    monkeypatch.setenv("EDGE_ACCESS_MAX_FAILURES", "2")
    for _ in range(5):
        assert access.check(req())[1] == 401
    assert access.check(req(CODE)) is None


def test_failures_expire_after_the_window(monkeypatch):
    now = [0.0]
    lim = access.FailureLimiter(clock=lambda: now[0])
    monkeypatch.setenv("EDGE_ACCESS_MAX_FAILURES", "2")
    monkeypatch.setenv("EDGE_ACCESS_WINDOW_SECONDS", "60")
    lim.record_failure("ip")
    lim.record_failure("ip")
    assert lim.blocked("ip")
    now[0] = 61
    assert not lim.blocked("ip")


def test_client_ip_uses_trusted_proxy_hops(monkeypatch):
    r = req(ip="10.0.0.1", xff="spoofed, 203.0.113.7, 10.0.0.2")
    assert access.client_ip(r) == "10.0.0.1"  # no trusted proxies: socket address
    monkeypatch.setenv("EDGE_TRUSTED_PROXIES", "2")
    assert access.client_ip(r) == "203.0.113.7"  # the spoofed left-most value is ignored
