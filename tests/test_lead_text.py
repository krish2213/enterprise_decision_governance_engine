"""The Zoho lead Description for a salesperson (owner, 2026-12-29): stored facts in plain
words, no ids or codes, empty lines left out, under the length limit, and the same text in
the preview and the real send."""

import re

import pytest

from edge import crm, graph
from edge.lead_text import DESCRIPTION_LIMIT, build_description
from tests.test_crm import FakeHttp, oauth
from tests.test_ui_flow import E749_CC, E749_MATRIX, E749_OUTCOME

RUN_ID = "e749db6430b5408393c22f60d30e65fc"
# Synthetic first-call questions; the fixture is shaped like run e749db64, not copied.
QUESTIONS = [
    {"question": "Which supplier code of conduct do you expect R1 to cover?"},
    {"question": "How many of the 500 new European stores open in 2027?"},
    {"question": "Who runs the kitchen equipment tender?"},
    {"question": "A fourth question that is left out."},
]
DECISION = {"decision": "approve", "actor": "Sam Approver", "created_at": "2026-12-29T10:15:00Z"}
RAW = [
    r"\b[NRS]\d+\b",
    r"timing:\d",
    r"\brule \d",
    r"\d+ direct, \d+ partial",
    r"not_found|not_met|stated_priority|deal_breaker",
    r"\bthe (principal|client)\b",
]


def _e749(**kw):
    args = dict(org="Jollibee", principal="Middleby", run_id=RUN_ID, matrix=E749_MATRIX,
                cross_check=E749_CC, questions=QUESTIONS, decision=DECISION)  # fmt: skip
    return build_description(E749_OUTCOME, "Cross-checked", **(args | kw))


def test_e749_description_reads_for_a_salesperson():
    text = _e749()
    assert text == (
        "Outcome: Qualify Further\n"
        "Why: A must-have supplier requirement of Jollibee is not settled: "
        "“Suppliers must do business lawfully” (not proven yet).\n"
        "Proven:\n"
        "- Stated priority of Jollibee: Faster drive-thru service\n"
        "- Kitchen automation for: Faster drive-thru service (full match)\n"
        "- Stated priority of Jollibee: Expand to 500 stores in Europe\n"
        "- Buying signal: Jollibee opens a supplier tender for kitchen equipment (March 2027)\n"
        "Still open:\n"
        "- Supplier requirement not proven yet: Suppliers must do business lawfully\n"
        "- Match not confirmed: Menu R&D for: Plant-based menu\n"
        "Ask first:\n"
        "- Which supplier code of conduct do you expect “Suppliers must do business lawfully” "
        "to cover?\n"
        "- How many of the 500 new European stores open in 2027?\n"
        "- Who runs the kitchen equipment tender?\n"
        "Approved by: Sam Approver, 29 December 2026\n"
        "Cross-checked: a second model confirmed the claims listed as proven.\n"
        f"Run ID: {RUN_ID}"
    )
    for pattern in RAW:
        assert not re.search(pattern, text, re.I), pattern
    assert "\n\n" not in text and text.endswith(f"Run ID: {RUN_ID}")


def test_a_changed_outcome_leads_with_its_reason_and_keeps_the_rules_outcome():
    override = {"original": "Qualify Further", "outcome": "Pursue", "reason": "Budget confirmed"}
    text = _e749(override=override)
    assert text.startswith(
        "Outcome: Pursue (changed by the approver; the rules gave Qualify Further)\n"
        "Reason for the change: Budget confirmed\n"
    )


def test_without_a_cross_check_nothing_is_called_proven_and_empty_lines_are_left_out():
    text = build_description(E749_OUTCOME, "Not cross-checked", org="Jollibee",
                             principal="Middleby", run_id=RUN_ID, matrix=E749_MATRIX)  # fmt: skip
    assert "Proven:" not in text and "Approved by" not in text and "Ask first" not in text
    assert "Not cross-checked: no second model judged the claims" in text
    assert "Still open:\n- Supplier requirement not proven yet:" in text  # the rule's blocker
    assert "\n\n" not in text


def test_partly_cross_checked_is_said_plainly():
    text = build_description(E749_OUTCOME, "Partly cross-checked", org="Jollibee", run_id="x")
    assert "Partly cross-checked: a second model did not judge every claim" in text


@pytest.mark.parametrize(
    "reason, words",
    [
        ("Proven: size", "Proven: a company size deal-breaker."),
        ("All 3 need(s) are labelled None.", "None of Jollibee’s needs matches what Middleby offers."),
        ("Deal-breaker check(s) open: size, distress.",
         "Deal-breaker checks not settled yet: company size, financial distress."),
        ("No stated priority has a Direct match.",
         "No stated priority of Jollibee is fully met by Middleby."),
        ("No dated timing signal in the last 6 months.",
         "No dated sign in the last 6 months that Jollibee is buying."),
    ],
)  # fmt: skip
def test_each_rule_reason_is_in_plain_words(reason, words):
    text = build_description({**E749_OUTCOME, "reason": reason}, "Cross-checked",
                             org="Jollibee", principal="Middleby")  # fmt: skip
    assert f"Why: {words}" in text


def test_the_description_stays_under_zohos_limit_and_keeps_the_run_id():
    long = "x" * 900
    matrix = {**E749_MATRIX, "needs": [{**n, "statement": long} for n in E749_MATRIX["needs"]]}
    text = _e749(matrix=matrix, questions=[{"question": long}] * 3,
                 override={"outcome": "Pursue", "reason": long})  # fmt: skip
    assert len(text) <= DESCRIPTION_LIMIT
    assert text.endswith(f"Run ID: {RUN_ID}") and text.startswith("Outcome: Pursue")


def test_preview_and_real_send_carry_the_same_description(repo):
    run_id = repo.create_run("Jollibee", "Middleby")
    for kind, data in (("outcome", E749_OUTCOME), ("need_matrix", E749_MATRIX),
                       ("cross_check", E749_CC), ("pipeline", {"check_status": "Cross-checked"}),
                       ("outreach", {"first_call_questions": QUESTIONS})):  # fmt: skip
        repo.save_artifact(run_id, kind, data)
    repo.record_decision(run_id, "approve", "Sam Approver", "", None, "Qualify Further")
    preview = crm.lead_preview(graph.build_lead(repo, run_id, "Jollibee"))["fields"]
    http = FakeHttp()
    crm.push_with_code(oauth(http), "CODE", graph.build_lead(repo, run_id, "Jollibee"))
    [sent] = [kw["json"]["data"][0] for m, u, kw in http.calls if m == "POST" and "Leads" in u]
    assert sent["Description"] == preview["Description"]
    assert "Approved by: Sam Approver" in sent["Description"]
    assert sent["Description"].endswith(f"Run ID: {run_id}")
    assert "Kitchen automation for: Faster drive-thru service" in sent["Description"]
