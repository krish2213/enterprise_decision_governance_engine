"""Access code for actions that change something, and the wrong-code rate limit.

Protected actions (start a run, upload, principal setup, approve, reject, connect
Zoho, downloads and outreach) need the header `X-Edge-Access` to match
EDGE_ACCESS_CODE. Deny by default: with no code configured, or a code shorter than
MIN_CODE_LENGTH, every protected action is refused. Read-only views of past runs need
no code only for runs the owner marked as public samples, and are redacted
(edge/public_view.py); a private run answers like a run that does not exist.

Wrong codes are counted per client IP; after EDGE_ACCESS_MAX_FAILURES failures in
EDGE_ACCESS_WINDOW_SECONDS the IP is refused (429) until the window passes, even with
the right code. The count is in memory: one process (waitress) serves all requests.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import threading
import time
from collections import deque
from functools import wraps

HEADER = "X-Edge-Access"
MIN_CODE_LENGTH = 12


def configured_code() -> str | None:
    code = (os.getenv("EDGE_ACCESS_CODE") or "").strip()
    return code if len(code) >= MIN_CODE_LENGTH else None


def code_matches(provided: str | None) -> bool:
    """Constant-time comparison (of digests, so lengths do not leak)."""
    expected = configured_code()
    if expected is None or not provided:
        return False
    a = hashlib.sha256(provided.strip().encode("utf-8")).digest()
    b = hashlib.sha256(expected.encode("utf-8")).digest()
    return hmac.compare_digest(a, b)


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


class FailureLimiter:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._fails: dict[str, deque] = {}
        self._lock = threading.Lock()

    def _window(self) -> int:
        return _int_env("EDGE_ACCESS_WINDOW_SECONDS", 900)

    def _prune(self, q: deque, now: float) -> None:
        while q and now - q[0] > self._window():
            q.popleft()

    def blocked(self, ip: str) -> bool:
        now = self._clock()
        with self._lock:
            q = self._fails.get(ip)
            if not q:
                return False
            self._prune(q, now)
            return len(q) >= _int_env("EDGE_ACCESS_MAX_FAILURES", 5)

    def record_failure(self, ip: str) -> None:
        now = self._clock()
        with self._lock:
            q = self._fails.setdefault(ip, deque())
            self._prune(q, now)
            q.append(now)
            if len(self._fails) > 10_000:  # bound memory under a flood of IPs
                self._fails.pop(next(iter(self._fails)))

    def reset(self) -> None:
        with self._lock:
            self._fails.clear()


limiter = FailureLimiter()


def client_ip(request) -> str:
    """The client's IP. Behind proxies, EDGE_TRUSTED_PROXIES says how many hops
    appended themselves to X-Forwarded-For (0: use the socket address)."""
    hops = 0
    try:
        hops = max(0, int(os.getenv("EDGE_TRUSTED_PROXIES", "0")))
    except ValueError:
        hops = 0
    if hops:
        chain = [p.strip() for p in request.headers.get("X-Forwarded-For", "").split(",") if p]
        if len(chain) >= hops:
            return chain[-hops]
    return request.remote_addr or "unknown"


def check(request) -> tuple[dict, int] | None:
    """None if the request may proceed; otherwise (json body, status)."""
    ip = client_ip(request)
    if limiter.blocked(ip):
        return {"success": False, "error": "Too many wrong access codes. Try again later."}, 429
    if configured_code() is None:
        return {
            "success": False,
            "error": "This server has no access code configured: actions are disabled.",
            "read_only": True,
        }, 503
    provided = request.headers.get(HEADER)
    if not code_matches(provided):
        if provided:  # only a wrong code counts; a missing one is just read-only use
            limiter.record_failure(ip)
        return {
            "success": False,
            "error": "Access code required for this action.",
            "read_only": True,
        }, 401
    return None


def is_owner(request) -> bool:
    """For read routes: True only with the right code from an IP that is not blocked. A
    wrong code counts towards the limit here too, so private runs cannot be found by
    guessing codes on a read route; a missing code is just a visitor."""
    ip = client_ip(request)
    if limiter.blocked(ip):
        return False
    provided = request.headers.get(HEADER)
    if code_matches(provided):
        return True
    if provided:
        limiter.record_failure(ip)
    return False


def require_access(view):
    """Flask view decorator: refuse unless the access code is right."""
    from flask import jsonify, request

    @wraps(view)
    def wrapper(*args, **kwargs):
        refused = check(request)
        if refused:
            body, status = refused
            return jsonify(body), status
        return view(*args, **kwargs)

    return wrapper
