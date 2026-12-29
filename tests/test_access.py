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


def test_retry_after_counts_down_to_the_end_of_the_block(monkeypatch):
    now = [0.0]
    lim = access.FailureLimiter(clock=lambda: now[0])
    monkeypatch.setenv("EDGE_ACCESS_MAX_FAILURES", "2")
    monkeypatch.setenv("EDGE_ACCESS_WINDOW_SECONDS", "60")
    assert lim.retry_after("ip") == 0
    lim.record_failure("ip")
    now[0] = 10
    lim.record_failure("ip")
    assert lim.retry_after("ip") == 50  # the first failure leaves the window at 60
    now[0] = 59.5
    assert lim.retry_after("ip") == 1
    now[0] = 61
    assert lim.retry_after("ip") == 0 and not lim.blocked("ip")


def test_blocked_answer_says_when_and_not_that_the_code_is_wrong(monkeypatch):
    monkeypatch.setenv("EDGE_ACCESS_MAX_FAILURES", "2")
    for _ in range(2):
        access.check(req("wrong"))
    body, status = access.check(req(CODE))
    assert status == 429 and body["blocked"] is True
    assert 0 < body["retry_after_seconds"] <= 900
    assert "wrong" not in body["error"].lower()


# Documentation ranges only (RFC 5737, RFC 3849): never real clients.
CHAIN = "198.51.100.23, 192.0.2.9, 10.1.2.3"


def test_proxy_info_masks_every_address_and_marks_the_used_entry(monkeypatch):
    monkeypatch.setenv("EDGE_TRUSTED_PROXIES", "1")
    info = access.proxy_info(req(ip="10.9.8.7", xff=CHAIN))
    assert info["trusted_proxies"] == 1 and info["entries"] == 3
    assert [e["position"] for e in info["chain"]] == [1, 2, 3]
    assert [e["from_right"] for e in info["chain"]] == [3, 2, 1]
    assert [e["masked"] for e in info["chain"]] == ["198.51.x.x", "192.0.x.x", "10.1.x.x"]
    assert info["chain"][2]["kind"] == "private"
    assert info["used"] == {
        "source": "X-Forwarded-For",
        "position": 3,
        "kind": "private",
        "masked": "10.1.x.x",
    }
    assert info["socket"]["masked"] == "10.9.x.x"
    text = repr(info)
    for full in ("198.51.100.23", "192.0.2.9", "10.1.2.3", "10.9.8.7"):
        assert full not in text


def test_proxy_info_public_private_ipv6_and_junk(monkeypatch):
    monkeypatch.setenv("EDGE_TRUSTED_PROXIES", "2")
    info = access.proxy_info(req(xff="8.8.8.8, 2001:db8:85a3::8a2e:370:7334, evil<script>"))
    kinds = [(e["kind"], e["masked"]) for e in info["chain"]]
    assert kinds[0] == ("public", "8.8.x.x")
    assert kinds[1] == ("private", "2001:0db8:x:x:x:x:x:x")  # documentation range
    assert kinds[2] == ("not an address", None)  # its text is never echoed
    assert "evil" not in repr(info) and "370" not in repr(info)
    assert info["used"]["position"] == 2


def test_proxy_info_without_a_chain_uses_the_socket(monkeypatch):
    monkeypatch.setenv("EDGE_TRUSTED_PROXIES", "1")
    info = access.proxy_info(req(ip="10.0.0.5"))
    assert info["entries"] == 0 and info["chain"] == []
    assert info["used"]["source"] == "socket address" and info["used"]["position"] is None
    assert info["used"]["masked"] == "10.0.x.x"
