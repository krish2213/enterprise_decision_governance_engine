"""The live activity (owner, 2027-01-02, decision 0020): each line from the fields saved
with its step, and without them; nothing unsafe in an event; the line that ends a run; and
who may see who stopped it. Fakes only."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from edge.activity import (
    LINES_KEY,
    NEWS_TOOL,
    SAFE_FIELDS,
    WEB_TOOL,
    disputed_kinds,
    ending_line,
    found_by_tool,
    line,
    lines,
)
from tests.fakes import set_created
from tests.test_api import client  # noqa: F401
from tests.test_pipeline_offline import pipeline, with_need  # noqa: F401

AT = "2027-01-02T09:00:00+00:00"
COMPANY = ("company_analyst", "company_context")
REVIEW, CHECK = ("auditor", "review"), ("cross_check", "cross_check")
MAILS = ("outreach_strategist", "outreach_generation")
SEARCH = {"action": "search", "query": "Acme plans"}
PAGE = {"action": "read_page", "title": "Acme grows", "site": "news.example"}


def step(who, data, kind="milestone", detail="SECRET TEXT"):
    return {"agent": who[0], "tool": who[1], "kind": kind, "detail": detail, "data": data,
            "timestamp": AT}  # fmt: skip


def research(**data):
    return step(("researcher", data.get("action", "x")), {"n": 1} | data, "research")


LINES = [
    (step(("company_analyst", "documents"), {"documents": True}), "Company Analyst opened FlameX’s documents"),
    (step(("company_analyst", "documents"), {"documents": True, "prospect_documents": True}),
     "Company Analyst opened FlameX’s documents and the prospect documents"),
    (step(("company_analyst", "documents"), {"documents": False}), None),
    (step(COMPANY, {"services": 9, "certificates": 6}), "9 services and 6 certificates found"),
    (step(COMPANY, {"services": 1, "certificates": 0}), "1 service and no certificates found"),
    (step(COMPANY, {"services": 9}), "9 services found"),
    (step(COMPANY, {}), "Services and certificates read"),
    (step(("client_collector", NEWS_TOOL), {"news_items": 20}), "Client Collector searched the news: 20 items"),
    (step(("client_collector", NEWS_TOOL), {}), "Client Collector searched the news"),
    (step(("client_collector", WEB_TOOL), {"web_topics": 7}), "Client Collector searched the web: 7 topics"),
    (step(("client_collector", WEB_TOOL), {}), "Client Collector searched the web"),
    (step(("client_synthesizer", "need_retry"), {}, "warning"),
     "No need was proven yet. Client Synthesizer is reading again"),
    (step(("scorer", "need_matrix"), {"needs": 3}), "Scorer compared 3 needs with the services"),
    (step(("scorer", "need_matrix"), {"needs": 0}), "No need was proven"),
    (step(("scorer", "need_matrix"), {}), "Scorer compared the needs with the services"),
    (step(REVIEW, {"review_status": "completed", "disputed": {}}),
     "Advocate and Skeptic challenged the result: nothing disputed"),
    (step(REVIEW, {"review_status": "completed", "disputed": {"need": 2, "timing": 1}}),
     "Advocate and Skeptic challenged the result: 2 needs and 1 timing signal disputed"),
    (step(REVIEW, {"review_status": "completed"}), "Advocate and Skeptic challenged the result"),
    (step(REVIEW, {"review_status": "disabled"}), "The review is turned off on this server"),
    (step(REVIEW, {"review_status": "skipped"}), "Advocate and Skeptic had nothing to challenge"),
    (step(REVIEW, {"review_status": "failed"}, "error"), "The review couldn’t be finished"),
    (step(CHECK, {"status": "Cross-checked", "confirmed": 5, "rejected": 1, "unchecked": 0}),
     "Quality Assurance confirmed 5 of 6 claims"),
    (step(CHECK, {"status": "Partly cross-checked", "confirmed": 3, "rejected": 1, "unchecked": 2}),
     "Quality Assurance confirmed 3 of 6 claims, 2 not checked"),
    (step(CHECK, {"status": "Not cross-checked", "confirmed": 0, "rejected": 0, "unchecked": 6}),
     "Quality Assurance couldn’t check the claims"),
    (step(CHECK, {"status": "Cross-checked"}), "Quality Assurance checked the claims"),
    (research(**SEARCH, result_count=5), "Searched “Acme plans”: 5 results"),
    (research(**SEARCH, result_count=0), "Searched “Acme plans”: none"),
    (research(**SEARCH), "Searched “Acme plans”"),
    (research(**SEARCH, failed=True), "Searched “Acme plans”: the search failed"),
    (research(**SEARCH, direction="outdated", result_count=0), "Searched for signs the plan was dropped: none"),
    (research(**SEARCH, direction="oppose"), "Searched for evidence against it"),
    (research(**SEARCH, direction="support", result_count=1), "Searched “Acme plans”: 1 result"),
    (research(action="search"), "Searched the web"),
    (research(**PAGE), "Read “Acme grows”, news.example"),
    (research(**PAGE, answer="confirmed", item_kind="priorities"), "Found the need in “Acme grows”, news.example"),
    (research(**PAGE, answer="confirmed", item_kind="timing"), "Found proof in “Acme grows”, news.example"),
    (research(**PAGE, answer="refuted"), "Found evidence against it in “Acme grows”, news.example"),
    (research(**PAGE, answer="not_found"), "No proof found in “Acme grows”, news.example"),
    (research(**PAGE, answer="not_found", names_company=True), "No proof found in “Acme grows”, news.example"),
    (research(**PAGE, answer="not_found", names_company=False), "“Acme grows” doesn’t name Jollibee, news.example"),
    (research(**PAGE, failed=True), "Couldn’t open “Acme grows”, news.example"),
    (research(action="read_page", title="Acme grows", answer="not_found"), "No proof found in “Acme grows”"),
    (research(action="read_page", site="news.example", answer="confirmed"), "Read an article on news.example"),
    (research(action="read_page"), "Read an article"),
    (research(action="read_docs"), "Researcher read FlameX’s documents"),
    (research(action="read_page", refused=True, reason="page already read"), "Sent back by a rule: page already read"),
    (research(action="search", refused=True), "Sent back by a rule"),
    (research(action="finish"), None),
    (step(("researcher", "research"), {"status": "completed"}), None),
    (step(("researcher", "research"), {"status": "skipped", "reason": "nothing open"}), "Research skipped: nothing open"),
    (step(("researcher", "research"), {"status": "failed"}), "Research stopped early"),
    (step(("reporter", "reasoning"), {}), "Report written"),
    (step(MAILS, {"questions": 2}), "Emails and 2 first-call questions drafted"),
    (step(MAILS, {"questions": 1}), "Emails and 1 first-call question drafted"),
    (step(MAILS, {"questions": 0}), "Emails drafted"),
    (step(MAILS, {}), "Emails drafted"),
    (step(MAILS, {"status": "failed"}, "error"), "The emails couldn’t be written"),
    (step(MAILS, {"status": "skipped"}), "No emails are written for this outcome"),
    (step(MAILS, {"status": "sent_back"}, "warning"), "An email draft was sent back by a check"),
    (step(("scorer", "ai_service"), None, "ai_wait", "The AI service is busy. Trying again in 5 s"),
     "The AI service is busy. Trying again in 5 s"),
    (step(("scorer", "ai_service"), None, "ai_ok", "The AI service is answering again."),
     "The AI service is answering again."),
    (step(("auditor", "approver_note"), None), None),  # an agent's own words: no line
    (step(("scorer", "outcome"), None), None),
]  # fmt: skip


@pytest.mark.parametrize("row,expected", LINES, ids=[f"{i}-{e}" for i, (_, e) in enumerate(LINES)])
def test_each_line_comes_from_its_saved_fields(row, expected):
    made = line(row, "Jollibee", "FlameX")
    assert (made and made["text"]) == expected
    assert "SECRET" not in json.dumps(made)


def test_only_named_fields_reach_an_event():
    secret = {"quote": "SECRET PAGE", "snippet": "SECRET PAGE", "key": "SECRET KEY", "url": "x",
              "check": {"reason": "SECRET PAGE"}}  # fmt: skip
    for row, _ in LINES:
        made = line({**row, "data": {**(row["data"] or {}), **secret}}, "Jollibee", "FlameX")
        if made and row["kind"] not in ("ai_wait", "ai_ok"):
            assert "SECRET" not in json.dumps(made)
            assert set(made) <= {*SAFE_FIELDS, "at", "agent", "kind", "icon", "text", "tone"}


def test_a_researcher_step_logged_again_after_its_check_shows_once():
    early = research(**PAGE, started_at=AT)
    late = research(**PAGE, started_at=AT, answer="confirmed", item_kind="need")
    assert [e["text"] for e in lines([early, late], "Jollibee", "FlameX")] == [
        "Found the need in “Acme grows”, news.example"
    ]


def test_disputed_items_are_counted_by_kind():
    ids = ["N1", "N2", "R1", "timing:0", "size"]
    assert disputed_kinds(ids) == {"need": 2, "requirement": 1, "timing": 1, "check": 1}


def test_the_collectors_counts_come_from_what_was_stored(repo):
    run_id = repo.create_run("Acme")
    assert found_by_tool(repo, run_id, NEWS_TOOL) == {} == found_by_tool(repo, run_id, WEB_TOOL)
    for sid, kind in [("news:1", "news"), ("news:2", "news"), ("a", "web_a"), ("b", "web_b")]:
        repo.add_source(run_id, sid, kind, "text")
    assert found_by_tool(repo, run_id, NEWS_TOOL) == {"news_items": 2}
    assert found_by_tool(repo, run_id, WEB_TOOL) == {"web_topics": 2}
    assert found_by_tool(repo, run_id, "another_tool") is None


# ── the line that ends a run ──


@pytest.mark.parametrize(
    "fields,tries,name,expected",
    [
        ({"status": "stopped"}, None, "Ana", "Stopped by Ana"),
        ({"status": "stopped"}, None, None, "Stopped"),
        ({"status": "failed", "fail_reason": "ai_busy", "failed_agent": "scorer"}, 5, None,
         "The AI service didn’t answer after 5 tries"),
        ({"status": "failed", "fail_reason": "ai_busy"}, None, None, "The AI service didn’t answer"),
        ({"status": "failed", "fail_reason": "step_timeout", "failed_agent": "client_collector"}, None,
         None, "Client Collector couldn’t finish this step"),
        ({"status": "failed", "fail_reason": "review_failed", "failed_agent": "skeptic"}, None, None,
         "Skeptic couldn’t finish this step"),
        ({"status": "failed", "fail_reason": "ai_unreadable", "failed_agent": "auditor"}, None, None,
         "Reporter couldn’t finish this step"),
        ({"status": "failed", "fail_reason": "restarted"}, None, None, "The analysis stopped here"),
        ({"status": "failed"}, None, None, "The analysis stopped here"),
    ],
)  # fmt: skip
def test_the_ending_line(fields, tries, name, expected):
    assert ending_line(fields, AT, tries, name)["text"] == expected


def test_a_finished_run_has_no_ending_line():
    assert ending_line({"status": "awaiting_approval"}, AT, None, None) is None


def _get(c, run_id):
    return c.get(f"/api/runs/{run_id}/progress").get_json()


def test_only_signed_in_people_see_who_stopped_a_run(client, repo):  # noqa: F811
    run_id = repo.create_run("Acme", "P")
    set_created(repo, run_id, datetime.now(timezone.utc) - timedelta(seconds=90))
    repo.set_public_sample(run_id, True)
    repo.set_state(run_id, {"timeline": [], LINES_KEY: True})
    repo.add_step(run_id, *REVIEW, "Outcome was Pursue", "milestone",
                  {"review_status": "completed", "disputed": {}})  # fmt: skip
    repo.request_stop(run_id, "Zed")
    assert _get(client, run_id)["stopping"] is True
    repo.end_run(run_id, "stopped")
    owner, visitor = _get(client, run_id), _get(client.application.test_client(), run_id)
    assert owner["stopped_by"] == "Zed" and owner["events"][-1]["text"] == "Stopped by Zed"
    assert visitor["stopped_by"] is None and visitor["events"][-1]["text"] == "Stopped"
    assert "Zed" not in json.dumps(visitor)
    # The review's line stays; its summary, which may tell the outcome, does not.
    assert owner["events"][0]["text"].endswith("nothing disputed")
    assert "Pursue" not in json.dumps(owner)
    assert 90 <= owner["elapsed_seconds"] < 120


def test_the_saved_number_of_tries_is_shown(client, repo):  # noqa: F811
    run_id = repo.create_run("Acme")
    error_id = repo.add_error(run_id, {"stage": "ai_service", "agent_or_tool": "scorer", "error_type": "E",
                                       "error_message": "x", "context": {}})  # fmt: skip
    repo.note_tries(error_id, 5, [5, 10, 20, 40])
    repo.end_run(run_id, "failed", fail_reason="ai_busy", failed_agent="scorer", error_id=error_id)
    assert (
        _get(client, run_id)["events"][-1]["text"] == "The AI service didn’t answer after 5 tries"
    )


def test_a_real_run_saves_what_its_lines_need(pipeline, repo, monkeypatch, client):  # noqa: F811
    run_id = with_need(monkeypatch, repo)
    pipeline.main("Acme", "FlameX", run_id=run_id, repo=repo)
    texts = [e["text"] for e in _get(client, run_id)["events"]]
    assert texts == [
        "1 service and no certificates found",
        "Scorer compared 1 need with the services",
        "Advocate and Skeptic challenged the result: nothing disputed",
        "Quality Assurance couldn’t check the claims",
        "Research skipped: " + texts[4].partition(": ")[2],
        "Report written",
        "No emails are written for this outcome",
    ]
