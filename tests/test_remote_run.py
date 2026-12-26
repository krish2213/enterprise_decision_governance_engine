"""scripts/remote_run.py drives a deployed backend; tested with a fake transport."""

import sys
from pathlib import Path

import pytest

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
    assert "Gemini calls:  19 fresh" in out and "Serper:        6 credits" in out
    assert "11 verified, 0 failed" in out and "container peak incl. cache 380.5" in out


def test_run_reports_refusal():
    http = FakeHttp([(429, {"error": "Daily run cap reached"})])
    assert remote_run.run(http, "Acme", "P", None, sleep=lambda s: None) == 2


def test_failed_run_exits_1():
    http = FakeHttp(
        [
            (200, {"run_id": "r1"}),
            (200, {"status": "failed", "error_message": "x", "resources": {"limit_mb": 512}}),
        ]
    )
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


SCORING = {
    "score": None,
    "partial_score": 0.933,
    "scored_dimensions": 2,
    "total_dimensions": 6,
    "status": "insufficient_evidence",
    "coverage": 0.4,
    "min_coverage": 0.6,
    "required_dimensions": ["target_priority_demands"],
    "dimensions": {
        "target_priority_demands": {
            "status": "insufficient_evidence",
            "value": None,
            "weight": 0.4,
            "reason": "no verified client claim",
        },
        "target_size_fit": {"status": "scored", "value": 0.9, "weight": 0.2},
    },
}


def test_report_explains_the_scoring_review_and_open_errors():
    view = {
        "run_id": "r",
        "status": "awaiting_approval",
        "scoring": SCORING,
        "review": {"review_status": "skipped", "adjustment_reason": "Review skipped: x"},
        "errors": [
            {
                "stage": "search",
                "agent": "fetch_target_client_info",
                "error_type": "SearchConfigError",
                "error_message": "SERPER_API_KEY is not set.",
            }
        ],
    }
    text = "\n".join(remote_run.report(view, 10.0))
    assert "coverage 0.4 (needs 0.6 and target_priority_demands)" in text
    assert "no score; partial 0.933 over 2 of 6 dimensions (not a verdict)" in text
    assert "no verified client claim" in text and "value 0.9" in text
    assert "review:        skipped: Review skipped: x" in text
    assert "open error:    search/fetch_target_client_info: SearchConfigError" in text


def test_run_waits_for_the_memory_snapshot():
    done = {"run_id": "r1", "status": "awaiting_approval"}
    http = FakeHttp(
        [
            (200, {"run_id": "r1"}),
            (200, done),
            (200, done),
            (200, {**done, "resources": {"container_peak_mb": 470.0}}),
        ]
    )
    clock = Clock()
    assert remote_run.run(http, "A", "P", None, clock=clock, sleep=clock.sleep) == 0
    assert len(http.sent) == 4


def test_show_prints_a_run(capsys):
    http = FakeHttp([(200, {"run_id": "r9", "status": "awaiting_approval", "scoring": SCORING})])
    assert remote_run.show(http, "r9") == 0
    out = capsys.readouterr().out
    assert "r9" in out and "wall time:     n/a" in out


def test_show_unknown_run():
    http = FakeHttp([(404, {"error": "Run not found."})])
    assert remote_run.show(http, "nope") == 1


def test_every_command_wakes_the_server_first(monkeypatch):
    calls = []
    monkeypatch.setattr(remote_run.getpass, "getpass", lambda prompt: "code-123456789")
    monkeypatch.setattr(remote_run, "wake", lambda http: calls.append("wake") or 0)
    monkeypatch.setattr(remote_run, "show", lambda http, rid: calls.append(("show", rid)) or 0)
    assert remote_run.main(["--url", "https://x.invalid", "show", "r1"]) == 0
    assert calls == ["wake", ("show", "r1")]


def test_command_stops_when_the_server_does_not_wake(monkeypatch):
    monkeypatch.setattr(remote_run.getpass, "getpass", lambda prompt: "code-123456789")
    monkeypatch.setattr(remote_run, "wake", lambda http: 1)
    monkeypatch.setattr(remote_run, "show", lambda http, rid: pytest.fail("must not run"))
    assert remote_run.main(["--url", "https://x.invalid", "show", "r1"]) == 1


def test_network_failure_is_a_short_message_not_a_traceback(monkeypatch, capsys):
    monkeypatch.setattr(remote_run.getpass, "getpass", lambda prompt: "code-123456789")
    monkeypatch.setattr(remote_run, "wake", lambda http: 0)

    def boom(http, rid):
        raise TimeoutError("The read operation timed out")

    monkeypatch.setattr(remote_run, "show", boom)
    assert remote_run.main(["--url", "https://x.invalid", "show", "r1"]) == 1
    assert "network error: TimeoutError" in capsys.readouterr().out


@pytest.mark.parametrize("result", [0, 1])
def test_wake_command_returns_the_wake_result(monkeypatch, result):
    monkeypatch.setattr(remote_run, "wake", lambda http: result)
    assert remote_run.main(["--url", "https://x.invalid", "wake"]) == result


def test_report_breaks_claims_down_for_diagnosis():
    claim = {
        "dimension": "target_priority_demands",
        "side": "principal",
        "source_id": "principal_doc:1",
    }
    dropped = {
        "dimension": "target_priority_demands",
        "side": "client",
        "source_id": "client_doc:9",
        "reason": "quote_not_in_source",
        "statement": "The client wants faster drive-thru service " + "x" * 300,
        "quote": "q" * 300,
    }
    view = {
        "run_id": "r",
        "status": "awaiting_approval",
        "evidence": {
            "summary": {"total": 2, "verified": 1, "dropped": 1},
            "sources_by_kind": {"client_doc": 3, "principal_doc": 4, "web": 5},
            "verified": [claim],
            "dropped": [dropped],
        },
    }
    text = "\n".join(remote_run.report(view, 1.0))
    assert "sources:       client_doc 3, principal_doc 4, web 5" in text
    assert "  target_priority_demands/principal  verified 1, dropped 0" in text
    assert "  target_priority_demands/client     verified 0, dropped 1" in text
    assert "dropped:       target_priority_demands/client client_doc:9 quote_not_in_source" in text
    assert "The client wants faster drive-thru service" in text
    assert "q" * 81 not in text and "x" * 121 not in text  # no long document text


def test_report_says_when_no_claim_was_written_for_a_side():
    view = {
        "run_id": "r",
        "status": "awaiting_approval",
        "evidence": {
            "summary": {"total": 1, "verified": 1, "dropped": 0},
            "sources_by_kind": {"client_doc": 2},
            "verified": [{"dimension": "target_priority_demands", "side": "principal"}],
            "dropped": [],
        },
    }
    text = "\n".join(remote_run.report(view, 1.0))
    assert "  target_priority_demands/client     none written" in text


def test_report_shows_program_memory_and_the_tool_servers_peak():
    view = {
        "run_id": "r",
        "status": "awaiting_approval",
        "resources": {
            "container_peak_mb": 512.0,
            "container_anon_peak_mb": 431.2,
            "container_anon_now_mb": 380.0,
            "container_file_now_mb": 60.1,
            "process_peak_mb": 375.0,
            "tool_server_peak_mb": 98.4,
            "limit_mb": 512,
        },
    }
    text = "\n".join(remote_run.report(view, 1.0))
    assert "program memory peak 431.2 (app plus MCP child" in text
    assert "tool server (MCP child) peak 98.4" in text and "not recorded" not in text
    assert "children" not in text


def test_report_shows_need_matrix_retry_and_warning_steps():
    steps = [
        {
            "agent": "scorer",
            "tool": "calculate_relevance_score",
            "detail": "x",
            "kind": "milestone",
        },
        {
            "agent": "scorer",
            "tool": "need_matrix",
            "detail": "Need matrix: 1 direct",
            "kind": "milestone",
        },
        {
            "agent": "client_synthesizer",
            "tool": "need_retry",
            "detail": "asking once more",
            "kind": "warning",
        },
        {
            "agent": "auditor",
            "tool": "CompatibilityDebateEngine",
            "detail": "pipeline ran it",
            "kind": "warning",
        },
    ]
    lines = [line for line in remote_run.report({"steps": steps}, 1.0) if line.startswith("step:")]
    assert lines == [
        "step:          scorer/need_matrix: Need matrix: 1 direct",
        "step:          client_synthesizer/need_retry: asking once more",
        "step:          auditor/CompatibilityDebateEngine: pipeline ran it",
    ]


def test_report_prints_the_need_matrix_with_dropped_reasons():
    m = {
        "stated_priorities": 1,
        "counts": {"direct": 1, "partial": 0, "none": 0, "unknown": 0},
        "services": [{"id": "S1", "statement": "Forecasting"}],
        "needs": [
            {
                "id": "N1",
                "kind": "stated_priority",
                "statement": "Cut waste",
                "match": {
                    "label": "Direct",
                    "service_id": "S1",
                    "matched_by": "scorer",
                    "reason": "fits",
                },
            }
        ],
        "timing": {
            "in_window": 0,
            "window_months": 6,
            "as_of": "2026-12-24",
            "signals": [
                {
                    "date": None,
                    "date_status": "undated",
                    "within_window": False,
                    "statement": "Tender",
                    "source_id": "news:a",
                }
            ],
        },
        "facts": [{"kind": "employees", "value": "1,000 staff", "source_id": "web_x:b"}],
        "deal_breaker_settings": {
            "min_employees": {"value": 100, "source": "default"},
            "unsupported_regulations": {"values": [], "source": "default", "applies": False},
        },
        "dropped": [{"item": "service", "id": "S2", "reason": "wrong_side"}],
    }
    text = "\n".join(remote_run.report({"need_matrix": m}, 1.0))
    assert "need N1 (stated_priority): Cut waste -> Direct S1 by scorer: fits" in text
    assert "no date (undated, in window False): Tender [news:a]" in text
    assert "fact:          employees: 1,000 staff [web_x:b]" in text
    assert "min employees 100 (default)" in text
    assert "dropped service S2: wrong_side" in text


def test_report_prints_the_outcome_rule_checks_and_gaps():
    o = {
        "outcome": "Monitor",
        "rule": 5,
        "rule_text": "No dated timing signal within the timing window.",
        "reason": "No dated timing signal in the last 6 months.",
        "deal_breakers": {
            "size": {"status": "clear", "figure": 9000, "minimum": 100},
            "distress": {"status": "clear"},
        },
        "gaps": [{"kind": "timing", "text": "Undated: Tender"}],
    }
    text = "\n".join(remote_run.report({"outcome": o}, 1.0))
    assert (
        "OUTCOME:       Monitor (rule 5: No dated timing signal within the timing window.)" in text
    )
    assert "check size: clear, figure 9000 vs minimum 100" in text
    assert "check distress: clear" in text
    assert "gap (timing): Undated: Tender" in text


def test_outcome_runs_print_no_v1_score_or_dimension_lines():
    """Live run 6c121557 printed "scoring: not recorded" and "?/client none written"."""
    view = {
        "outcome": {"outcome": "Monitor", "rule": 5, "rule_text": "r", "reason": "x"},
        "evidence": {
            "sources_by_kind": {"client_doc": 1},
            "summary": {"total": 1, "verified": 1, "dropped": 0},
            "verified": [{"item": "need", "id": "N1", "source_id": "client_doc:c"}],
            "dropped": [{"item": "fact", "id": "F1", "reason": "unknown_sentence"}],
        },
    }
    text = "\n".join(remote_run.report(view, 1.0))
    assert "scoring:" not in text and "none written" not in text and "?/" not in text
    assert "sources:       client_doc 1" in text and "OUTCOME:       Monitor" in text


def test_cross_check_lines_show_every_failure_and_each_rejection():
    cc = {
        "check_status": "Partly cross-checked",
        "reason": "11 of 19 claim(s) judged; the rest not checked. first try [a]: x; retry [a]: y",
        "claims": [{"id": "N1:match", "claim": "S1 fully meets N1"}],
        "verdicts": [{"id": "N1:match", "supported": False, "reason": "not stated"}],
        "unchecked": ["timing:0"],
        "failures": ["first try [timing:0]: cut off", "retry [timing:0]: cut off"],
        "requests": 5,
    }
    text = "\n".join(remote_run.report({"cross_check": cc}, 1.0))
    assert (
        "cross-check:   Partly cross-checked: 11 of 19 claim(s) judged; the rest not checked."
        in text
    )
    assert "  rejected N1:match: S1 fully meets N1 | not stated" in text
    assert "  failure:     first try [timing:0]: cut off" in text
    assert "  failure:     retry [timing:0]: cut off" in text
    assert "  requests:    5 (retries included)" in text


def test_show_prints_first_call_questions(capsys):
    view = {
        "run_id": "r9",
        "org_name": "Acme Foods",
        "status": "awaiting_approval",
        "outcome": {"outcome": "Qualify Further", "rule": 4},
    }
    outreach = {
        "first_call_questions": [
            {"about": "Q1", "question": "Is a tender planned?", "open_item": "No timing"}
        ],
        "first_call_questions_dropped": 1,
    }
    http = FakeHttp([(200, view), (200, outreach)])
    assert remote_run.show(http, "r9") == 0
    assert http.sent[1]["path"] == "/api/runs/r9/outreach"  # this run's, not the org's latest
    out = capsys.readouterr().out
    assert "first-call questions: 1 (dropped 1)" in out and "Q1: Is a tender planned?" in out


def test_no_questions_fetched_without_outreach(capsys):
    view = {"run_id": "r9", "status": "awaiting_approval", "outcome": {"outcome": "Monitor"}}
    http = FakeHttp([(200, view)])
    assert remote_run.show(http, "r9") == 0
    assert len(http.sent) == 1


def test_report_prints_the_researchers_steps_and_results():
    from scripts.remote_run import report

    research = {
        "status": "completed",
        "reason": "the Researcher finished: done",
        "outcome_before": {"outcome": "Monitor", "rule": 5},
        "outcome_after": {"outcome": "Pursue", "rule": 6},
        "usage": {"llm_calls": 6, "searches": 2, "page_reads": 1},
        "plan": [{"item": "timing", "why": "look for a tender"}],
        "steps": [
            {"n": 1, "action": "search", "direction": "support", "item": "timing", "query": "Acme tender", "summary": "3 new result(s)"},
            {"n": 2, "action": "search", "direction": "oppose", "item": "timing", "query": "Acme tender", "rejected": "duplicate query"},
            {"n": 3, "action": "read_page", "item": "timing", "url": "https://x.example/a", "summary": "checked: not_found", "check": {"reason": "company check failed: no domain"}},
        ],
        "items": [{"id": "timing", "status": "not_found", "note": "nothing verified"}],
        "added": [],
    }  # fmt: skip
    text = "\n".join(report({"research": research}, 1.0))
    assert "research:      completed" in text
    assert "Monitor (rule 5) -> Pursue (rule 6)" in text
    assert "6 Gemini calls, 2 searches, 1 page reads" in text
    assert "REJECTED: duplicate query" in text and "check: company check failed" in text
    assert "item timing: not_found (nothing verified)" in text


def test_report_separates_fresh_and_cached_calls_credits_and_groq():
    from scripts.remote_run import report

    usage = {
        "gemini": {"calls": 21, "cache_hits": 3, "by_node": {"researcher": 7}},
        "serper": {"units": 12, "calls": 6, "cache_hits": 2, "by_node": {"researcher": 6}},
        "groq": {"calls": 3, "units": 3},
        "groq_tokens": {"units": 7526, "calls": 3},
    }
    text = "\n".join(report({"usage": usage}, 300.0))
    assert "21 fresh (count against the daily quota), 3 cached (free)" in text
    assert "Serper:        12 credits in 6 requests, 2 cached" in text
    assert "Groq:          3 requests, 7526 tokens" in text
    assert "wall time:     300 s" in text
    assert "program memory not recorded: read it in Render" in text


# ── public samples (owner, 2026-12-26) ──


@pytest.mark.parametrize("on", [True, False])
def test_set_public_sends_the_setting_and_reports_it(capsys, on):
    http = FakeHttp([(200, {"run_id": "r1", "public_sample": on})])
    assert remote_run.set_public(http, "r1", on) == 0
    assert http.sent == [{"method": "POST", "path": "/api/runs/r1/public",
                          "body": {"public": on}, "headers": None}]  # fmt: skip
    out = capsys.readouterr().out
    assert ("now a public sample" if on else "now private") in out


def test_set_public_reports_a_refusal(capsys):
    http = FakeHttp([(401, {"error": "Access code required for this action."})])
    assert remote_run.set_public(http, "r1", True) == 1
    assert "HTTP 401" in capsys.readouterr().out


@pytest.mark.parametrize("command,on", [("public", True), ("private", False)])
def test_public_and_private_commands_ask_for_the_code(monkeypatch, command, on):
    asked, calls = [], []
    monkeypatch.setattr(
        remote_run.getpass, "getpass", lambda p: asked.append(p) or "code-123456789"
    )
    monkeypatch.setattr(remote_run, "wake", lambda http: 0)
    monkeypatch.setattr(
        remote_run, "set_public", lambda http, rid, v: calls.append((http.code, rid, v)) or 0
    )
    assert remote_run.main(["--url", "https://x.invalid", command, "r1"]) == 0
    assert asked and calls == [("code-123456789", "r1", on)]


def test_public_needs_a_run_id():
    with pytest.raises(SystemExit):
        remote_run.main(["--url", "https://x.invalid", "public"])
