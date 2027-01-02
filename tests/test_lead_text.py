"""The Zoho lead's Description (owner, 2027-01-02, decision 0022): short plain lines from
saved data, no names, codes or words about how edge works, and the same in the preview, the
real send and what is saved with the lead."""

import re

import pytest

from edge import crm, graph, result_view
from edge.client_words import client_text
from edge.lead_text import cut_at_word, description_text, lead_parts
from tests.test_crm import FakeHttp, oauth
from tests.test_ui_flow import E749_CC, E749_MATRIX, E749_OUTCOME

DECISION = {"decision": "approve", "actor": "Sam Approver", "created_at": "2026-12-29T20:15:00Z"}
ARTIFACTS = {"need_matrix": E749_MATRIX, "outcome": E749_OUTCOME, "cross_check": E749_CC}


def _parts(a=ARTIFACTS, org="Jollibee", **kw):
    view = result_view.build(a, org, "Middleby")
    args = {"known": view["known"], "decision": DECISION} | kw
    return lead_parts(view, org, "Middleby", **args)


def _lines(part, parts):
    return [{"id": r, "title": "T", "line": "L.", "crm_line": t} for r, t in parts.items()]


def _written(why, crm_lines):
    parts = {
        "headline": {"outcome": "Qualify Further", "headline": "H", "why": why},
        "reasons": {"reasons": _lines("reasons", crm_lines)},
    }
    return ARTIFACTS | {"result_lines": {"outcome": "Qualify Further", "parts": parts}}


def test_the_description_from_plain_lines():
    assert description_text(_parts()) == (
        "Outcome: Qualify further\n\n"
        "Reason: A real lead, with something still to confirm.\n\n"
        "Confirmed:\n"
        "\u2022 Faster drive-thru service\n"
        "\u2022 The company opens a supplier tender for kitchen equipment, March 2027\n"
        "\u2022 Kitchen automation for: Faster drive-thru service\n\n"
        "To be confirmed:\n"
        "\u2022 Supplier rule: Suppliers must do business lawfully\n"
        "\u2022 Product fit: Menu R&D for: Plant-based menu\n\n"
        "Approved by: Sam Approver, 30 December 2026"  # 29 December 20:15 UTC, in India
    )


def test_saved_lines_are_used_without_names_and_an_unsafe_one_is_replaced():
    parts = _parts(
        _written("Jollibee has a clear need, with one supplier rule left.",
                 {"N1": "Jollibee\u2019s plan to speed up its drive-thru",
                  "timing:0": "Quality Assurance confirmed a tender",
                  "R1": "Supplier rule on lawful business"})
    )  # fmt: skip
    assert parts["reason"] == "The company has a clear need, with one supplier rule left."
    assert parts["confirmed"][0] == "The company\u2019s plan to speed up its drive-thru"
    assert parts["confirmed"][1].startswith("The company opens a supplier tender")
    assert parts["to_be_confirmed"][0] == "Supplier rule on lawful business"


def test_a_reason_about_how_edge_works_gives_the_plain_one():
    parts = _parts(_written("Quality Assurance rejected the match.", {}))
    assert parts["reason"] == "A real lead, with something still to confirm."


def test_a_changed_outcome_gives_the_persons_own_words_whole():
    why = "Jollibee told us  about the budget. " * 20
    parts = _parts(override={"original": "Qualify Further", "outcome": "Pursue", "reason": why})
    assert parts["outcome"] == "Pursue" and parts["reason"] == " ".join(why.split())


@pytest.mark.parametrize(
    "outcome, rule, label",
    [("Pursue", 6, "Pursue"), ("Qualify Further", 4, "Qualify further"), ("Monitor", 5, "Monitor"),
     ("Do Not Pursue", 3, "Do not pursue"),
     ("Insufficient Evidence", 2, "Insufficient evidence")],
)  # fmt: skip
def test_each_outcome(outcome, rule, label):
    o = {"outcome": outcome, "rule": rule, "reason": "x", "deal_breakers": {}, "requirements": []}
    text = description_text(_parts({"outcome": o, "need_matrix": {}}, decision=None))
    open_fit = r"\n\nTo be confirmed:\n\u2022 [^\n]+" if rule == 4 else ""
    # An empty part is left out.
    assert re.fullmatch(rf"Outcome: {label}\n\nReason: [^\n]+\.{open_fit}", text)


def test_every_line_is_at_most_80_characters_cut_at_a_word():
    long = "a very long statement about growing in many regions at the same time " * 4
    m = {**E749_MATRIX, "needs": [{**n, "statement": long} for n in E749_MATRIX["needs"]]}
    text = description_text(
        _parts(ARTIFACTS | {"need_matrix": m}, decision={**DECISION, "actor": "Sam " * 25})
    )
    assert all(len(x) <= 80 for x in text.split("\n"))
    assert (
        "\u2022 A very long statement about growing in many regions at the same time a very\u2026"
        in text
    )
    assert text.endswith("\u2026, 30 December 2026")
    assert (
        cut_at_word("one two", 7) == "one two"
        and cut_at_word("one two three", 8) == "one two\u2026"
    )
    assert len(cut_at_word("x" * 200, 80)) == 80


def test_no_employee_number_goes_in_the_description():
    o = E749_OUTCOME | {"deal_breakers": {"size": {"status": "clear", "figure": 12355,
                                                   "minimum": 100}}}  # fmt: skip
    a = _written("It is big enough.", {"size": "12,355 employees", "N1": "Has 12,355 employees"})
    text = description_text(_parts(a | {"outcome": o}))
    assert "12,355" not in text and "Faster drive-thru service" in text


STAY = (
    "No documents confirm a budget yet.",
    "No sources state a date.",
    "IKEA plans AI tools in its warehouses.",
    "New business models are emerging.",
    "Step 1 is to confirm the supplier rule.",
    "A clear need and good timing.",
    "It hires estate agents and sells AI models.",
    "Its AI agents answer 2,000 calls a day.",
    "The company reviewed its store model and opened 3 sites.",
    "The auditor signs off the ISO 22000 certificate.",
    "Price is a deal-breaker for the buyer.",
    "Supplier rule 2 covers packaging.",
    "SEC Rule 5 applies to its filings.",
    "The model finds defects, and claims are reviewed by AI.",
    "Three pages of its plan cover delivery.",
    "It offers edge computing and a large language model for stores.",
)
GO = (
    "Quality Assurance rejected it.",
    "A second model disagreed.",
    "The cross-check passed.",
    "Two claims were cross-checked.",
    "The Researcher read the annual report.",
    "Our AI found a fit.",
    "Eight AI agents reviewed this lead.",
    "The need was confirmed by the model.",
    "The model could not confirm the date.",
    "This report was written by software.",
    "Rule 4 fired.",
    "The outcome follows rule 4.",
    "See N1.",
    "It rests on timing:0.",
    "The run ID is in the log.",
    "Searched 5 web topics.",
    "It took 4 searches.",
    "7 pages were read.",
    "We read two news articles.",
)


@pytest.mark.parametrize("text", STAY)
def test_an_ordinary_business_sentence_stays(text):
    assert client_text(f"First. {text} Last.") == f"First. {text} Last."


@pytest.mark.parametrize("text", GO)
def test_only_the_sentence_about_how_edge_works_goes(text):
    assert client_text(f"First. {text} Last.") == "First. Last."
    assert client_text(text) == ""


@pytest.mark.parametrize(
    "text, known, left",
    [
        ("It uses S3 storage.", "S3 storage for stores", "It uses S3 storage."),
        ("It grows in the U.S. Midwest. Rule 4 fired.", "", "It grows in the U.S. Midwest."),
        ("It grows in the U.S. The cross-check passed.", "", "It grows in the U.S."),
        ("Acme Inc. Europe was cross-checked. Call now.", "", "Call now."),
        ("One.\n\nRule 4 fired.\n\nTwo.", "", "One.\n\nTwo."),
        (None, "", ""),
    ],
)
def test_client_text(text, known, left):
    assert client_text(text, known) == left


def test_a_lead_line_loses_only_the_sentence_about_edge():
    a = _written("It is ready.", {"N1": "Faster drive-thru service. The cross-check passed."})
    text = description_text(_parts(a))
    assert "\u2022 Faster drive-thru service\n" in text and "cross-check" not in text


def _run(repo, **more):
    run_id = repo.create_run("Jollibee", "Middleby")
    data = ARTIFACTS | {"pipeline": {"check_status": "Cross-checked"}} | more
    for kind, value in data.items():
        repo.save_artifact(run_id, kind, value)
    repo.record_decision(run_id, "approve", "Sam Approver", "", None, "Qualify Further")
    return run_id


def test_preview_send_and_saved_record_are_the_same(repo):
    size = {"size": {"status": "clear", "figure": 12355, "minimum": 100}}
    run_id = _run(
        repo,
        outcome=E749_OUTCOME | {"deal_breakers": size},
        contacts={"status": "found", "email": "info@jollibee.example",
                  "contact_url": "https://jollibee.example/contact"},
    )  # fmt: skip
    lead = graph.build_lead(repo, run_id, "Jollibee")
    http = FakeHttp()
    out = crm.push_with_code(oauth(http), "CODE", lead)
    [sent] = [kw["json"]["data"][0] for m, u, kw in http.calls if m == "POST" and "Leads" in u]
    assert sent == crm.lead_preview(lead)["fields"] == out["fields"]
    assert out["parts"] == lead.parts and description_text(out["parts"]) == sent["Description"]
    assert out["sent_at"] and out["action"] and out["approver"]
    assert {k: v for k, v in sent.items() if k != "Description"} == {
        "Last_Name": "Jollibee", "Company": "Jollibee", "Lead_Source": "Web Research",
        "Lead_Status": "Not Contacted", "Email": "info@jollibee.example",
        "Website": "https://jollibee.example/contact", "No_of_Employees": 12355,
    }  # fmt: skip


def test_a_missing_value_is_not_sent(repo):
    fields = crm.lead_preview(graph.build_lead(repo, _run(repo), "Jollibee"))["fields"]
    assert set(fields) == {"Last_Name", "Company", "Lead_Source", "Lead_Status", "Description"}


def test_an_analysis_from_before_the_rules_keeps_its_recorded_outcome(repo):
    run_id = repo.create_run("Acme")
    repo.save_artifact(run_id, "pipeline", {"classification": "proceed", "scores": {}})
    lead = graph.build_lead(repo, run_id, "Acme")
    assert lead.description.startswith("Outcome: Proceed") and "Confirmed" not in lead.description
