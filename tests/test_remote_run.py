"""scripts/remote_run.py drives a deployed backend; tested with a fake transport."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import remote_run  # noqa: E402


class FakeHttp:
    def __init__(self, responses):
        self.responses, self.sent = list(responses), []

    def request(self, method, path, body=None, headers=None, data=None, content_type=None):
        self.sent.append({"method": method, "path": path, "body": body, "headers": headers})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_wake_retries_until_healthy(capsys):
    clock = Clock()
    http = FakeHttp(
        [
            ConnectionRefusedError(),
            (503, {"status": "degraded"}),
            (200, {"status": "ok"}),
            (200, {}),
        ]
    )
    assert remote_run.wake(http, clock=clock, sleep=clock.sleep) == 0
    assert "awake after 10 s" in capsys.readouterr().out


def test_wake_gives_up_after_the_limit():
    clock = Clock()
    http = FakeHttp([TimeoutError()] * 100)
    assert remote_run.wake(http, clock=clock, sleep=clock.sleep, limit=20) == 1


def test_principal_skips_upload_when_indexed():
    http = FakeHttp([(200, {"ready": True, "chunks": 4})])
    assert remote_run.principal(http, Path("unused.txt")) == 0
    assert len(http.sent) == 1


def test_principal_uploads_when_missing(tmp_path):
    doc = tmp_path / "p.txt"
    doc.write_text("FlameX Foods sells sauces.")
    http = FakeHttp([(200, {"ready": False}), (200, {"message": "ok"})])
    assert remote_run.principal(http, doc) == 0
    assert http.sent[1]["path"] == "/api/upload/principal"


def test_multipart_carries_the_file(tmp_path):
    doc = tmp_path / "c.txt"
    doc.write_bytes(b"hello")
    data, ctype = remote_run.multipart(doc)
    assert ctype.startswith("multipart/form-data; boundary=")
    assert b'filename="c.txt"' in data and b"hello" in data


def test_run_names_its_upload_and_reports(tmp_path, capsys):
    doc = tmp_path / "c.txt"
    doc.write_text("client")
    final = {
        "run_id": "r1",
        "status": "awaiting_approval",
        "usage": {
            "gemini": {"calls": 19, "cache_hits": 0, "by_node": {"scorer": 2}},
            "serper": {"units": 6, "calls": 6},
        },
        "review": {"base_score": 0.7, "reviewed_score": 0.75, "classification": "proceed"},
        "evidence": {"summary": {"total": 11, "verified": 11, "dropped": 0}},
        "resources": {"container_peak_mb": 380.5, "limit_mb": 512},
    }
    http = FakeHttp(
        [
            (200, {"upload_id": "u1", "message": "uploaded"}),
            (200, {"run_id": "r1"}),
            (200, {"status": "running", "current_agent": "scorer"}),
            (200, final),
        ]
    )
    clock = Clock()
    assert remote_run.run(http, "Acme", "P", doc, clock=clock, sleep=clock.sleep) == 0
    assert http.sent[1]["body"]["upload_ids"] == ["u1"]
    out = capsys.readouterr().out
    assert "Gemini calls:  19" in out and "serper:  6 units" in out
    assert "11 verified, 0 failed" in out and "container peak 380.5" in out


def test_run_reports_refusal():
    http = FakeHttp([(429, {"error": "Daily run cap reached"})])
    assert remote_run.run(http, "Acme", "P", None, sleep=lambda s: None) == 2


def test_failed_run_exits_1():
    http = FakeHttp([(200, {"run_id": "r1"}), (200, {"status": "failed", "error_message": "x"})])
    assert remote_run.run(http, "Acme", "P", None, sleep=lambda s: None) == 1


def test_proxy_check_ok_when_spoofing_does_not_escape_the_limit():
    http = FakeHttp([(401, {})] * 5 + [(429, {})])
    assert remote_run.proxy_check(http) == 0
    spoofs = {s["headers"]["X-Forwarded-For"] for s in http.sent}
    assert len(spoofs) == 6


def test_proxy_check_fails_when_never_blocked():
    http = FakeHttp([(401, {})] * 6)
    assert remote_run.proxy_check(http) == 1


def test_report_never_contains_the_access_code():
    http = remote_run.Http("https://example.invalid", "secret-code-12345")
    lines = remote_run.report({"run_id": "r", "status": "completed"}, 1.0)
    assert all("secret-code" not in line for line in lines)
    assert http.code == "secret-code-12345"
