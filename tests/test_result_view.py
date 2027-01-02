"""The Result page's fields (edge/result_view.py): states, ticks, reasons and steps come
from stored data, for new and old analyses, and who may see what."""

import copy
import re

import pytest

from edge.result_view import build, public, with_lines
from edge.run_view import reasons
from tests.test_api_public import H, client  # noqa: F401
from tests.test_ui_flow import E749_CC, E749_LINKS, E749_MATRIX, E749_OUTCOME

SIZE = {"status": "clear", "figure": 12355, "minimum": 100, "quote": "12,355 employees",
        "source_id": "web_company_size_and_scale:0"}  # fmt: skip


def make(outcome="Qualify Further", rule=4, matrix=None, cc=E749_CC, **kw):
    o = E749_OUTCOME | {"outcome": outcome, "rule": rule} | kw.pop("o", {})
    o["deal_breakers"] = o["deal_breakers"] | kw.pop("checks", {})
    a = {"need_matrix": matrix or E749_MATRIX, "outcome": o, "cross_check": cc} | kw.pop("a", {})
    return build(a, "Jollibee", "Middleby", links=E749_LINKS, counts={"news": 20, "web_a": 2}, **kw)


def answers(view):
    return {a["key"]: a for a in view["answers"]}


EMPTY = {"needs": [], "services": [{"id": "S1", "statement": "Ovens"}], "timing": {"signals": []}}
UNPROVEN = {"deal_breakers": {}, "requirements": [], "gaps": [], "reason": "x"}


@pytest.mark.parametrize(
    "outcome,rule,kw,states",
    [
        ("Pursue", 6, {"o": {"requirements": [], "gaps": []}}, "good good good open good"),
        ("Qualify Further", 4, {}, "good good good open good"),
        ("Monitor", 5, {"matrix": E749_MATRIX | {"timing": {"signals": []}}}, "good good open open good"),
        ("Do Not Pursue", 1, {"checks": {"size": SIZE | {"status": "proven", "figure": 40}}},
         "good good good open bad"),
        ("Insufficient Evidence", 2, {"matrix": EMPTY, "cc": None, "o": UNPROVEN},
         "open open open open good"),
    ],
)  # fmt: skip
def test_each_outcomes_fields(outcome, rule, kw, states):
    v = make(outcome, rule, **kw)
    assert v["outcome"] == outcome and v["headline"] and v["why"]
    assert " ".join(a["state"] for a in v["answers"]) == states
    assert all(a["quote"] or a["note"] for a in v["answers"])  # a quote or a reason, always
    assert [s["key"] for s in v["steps"]] == ["collected", "first", "final"]
    assert v["steps"][-1]["title"] == f"Final answer: {outcome.capitalize()}"
    assert bool(v["questions"]) is (outcome != "Do Not Pursue")
    assert "'facts'" not in str(public(v))


def test_ticks_come_from_the_verdicts_never_from_the_words():
    cc = copy.deepcopy(E749_CC)
    for v in cc["verdicts"]:
        v["supported"] = False
    v = make(cc=cc)
    a = answers(v)
    assert {a[k]["state"] for k in ("need", "fit", "timing")} == {"open"}
    assert "Rejected by Quality Assurance" == a["fit"]["source"]["label"]
    lines = {"outcome": "Qualify Further", "parts": {"answers": {"answers": [
        {"key": "need", "answer": "Yes, confirmed", "note": None}]}}}  # fmt: skip
    changed = answers(with_lines(v, lines))["need"]
    assert changed["answer"] == "Yes, confirmed" and changed["state"] == "open"


def test_lines_written_for_another_outcome_are_not_used():
    head = {"headline": {"headline": "Go", "why": "w", "outcome": "Pursue"}}
    assert make(a={"result_lines": {"outcome": "Pursue", "parts": head}})["headline"] != "Go"


def test_every_claim_is_listed_with_its_verdict():
    cc = copy.deepcopy(E749_CC)
    cc["verdicts"] = [v for v in cc["verdicts"] if v["id"] != "R1"]
    v = make(cc=cc)
    assert [c["status"] for c in v["claims"]] == [
        "confirmed", "confirmed", "rejected", "confirmed", "not_checked", "confirmed",
    ]  # fmt: skip
    assert v["evidence"]["total"] == len(v["claims"]) == 6  # the challenge is not a claim
    assert v["evidence"]["text"].startswith("4 of 6 claims were confirmed. The one that failed")
    assert v["evidence"]["text"].endswith("1 couldn\u2019t be checked.")


@pytest.mark.parametrize(
    "matrix,cc,first",
    [
        (EMPTY, E749_CC, "A score needs at least one proven need."),
        (E749_MATRIX, None, "A score needs claims checked by Quality Assurance."),
        (E749_MATRIX, E749_CC | {"verdicts": []}, "A score needs checked claims."),
        (
            E749_MATRIX,
            E749_CC | {"claims": E749_CC["claims"][:2]},
            "A score needs at least 5 claims.",
        ),
    ],
)
def test_not_scored_says_why_on_two_lines(matrix, cc, first):
    e = make(matrix=matrix, cc=cc)["evidence"]
    assert e["percent"] is None and e["lines"][0] == first and len(e["lines"]) == 2


RESEARCH = {
    "status": "completed",
    "steps": [
        {"action": "search", "direction": "support", "status": "done"},
        {"action": "read_page", "status": "done", "site": "inquirer.net", "url": "https://i.net/a"},
        {"action": "finish", "rejected": "search first", "status": "rejected"},
        {"action": "search", "direction": "outdated", "status": "done"},
    ],
    "added": [{"what": "need:N3"}],
    "outcome_before": {"outcome": "Insufficient Evidence", "rule": 2},
    "outcome_after": {"outcome": "Qualify Further", "rule": 4},
}
TIMES = [
    {
        "agent": "company_analyst",
        "duration_seconds": 90.0,
        "started_at": "2026-12-30T11:20:47+00:00",
    },
    {"agent": "researcher", "duration_seconds": 46.2, "started_at": "2026-12-30T11:23:00+00:00"},
]


def test_the_steps_and_the_chart_of_an_analysis_with_research():
    created = "2026-12-30T11:20:00+00:00"
    v = make(a={"research": RESEARCH}, times=TIMES, created_at=created)
    assert [s["key"] for s in v["steps"]] == ["collected", "first", "found", "challenged", "final"]
    assert v["steps"][1]["title"] == "First answer: Insufficient evidence"
    assert v["steps"][2]["sites"] == ["jollibee.example", "inquirer.net"]
    rows = {r["key"]: r for r in v["agents"]["rows"]}
    assert rows["ready"]["seconds"] == 47 and rows["researcher"]["seconds"] == 46
    assert rows["scorer"]["seconds"] is None  # no time was saved: nothing is made up
    assert v["agents"]["selected"] == "researcher"  # it changed the outcome
    same = RESEARCH | {"outcome_after": RESEARCH["outcome_before"]}
    v = make(a={"research": same}, times=TIMES, created_at=created)
    assert v["agents"]["selected"] == "company_analyst"  # otherwise the longest


@pytest.mark.parametrize("status", ["skipped", "failed"])
def test_research_that_did_not_finish_is_not_a_step(status):
    v = make(a={"research": RESEARCH | {"status": status}})
    assert [s["key"] for s in v["steps"]] == ["collected", "first", "final"]


def test_failed_searches_and_page_reads_are_one_line():
    errors = [{"stage": "search"}, {"stage": "research_page"}, {"stage": "research_search"},
              {"stage": "news", "resolved": True}, {"stage": "contact_search"}]  # fmt: skip
    assert make(errors=errors)["missing"].startswith("Some web searches and page reads failed")
    assert make(errors=errors[3:])["missing"] is None


# ── reasons ──


def test_a_real_need_with_a_rejected_match_is_a_reason_to_go_ahead():
    cc = {"claims": [{"id": "N1", "item": "N1", "kind": "need", "claim": "c"},
                     {"id": "N1:match", "item": "N1", "kind": "match", "claim": "m"}],
          "verdicts": [{"id": "N1", "supported": True},
                       {"id": "N1:match", "supported": False, "reason": "no"}]}  # fmt: skip
    o = E749_OUTCOME | {"requirements": [], "disputed": ["N1"], "deal_breakers": {"size": SIZE},
                        "reason": "No stated priority has a Direct match."}  # fmt: skip
    matrix = E749_MATRIX | {"needs": E749_MATRIX["needs"][:1]}
    r = reasons(cc, matrix, o)
    assert [x["claim_id"] for x in r["go_ahead"]] == ["N1", "size"]
    # "No stated priority has a Direct match" and the rejected match say the same thing.
    [only] = r["hold_back"]
    assert only["claim_ids"] == ["N1:match"] and only["deciding"] and only["why"] == "no"


def test_the_size_check_is_listed_once_and_not_when_it_was_rejected():
    o = E749_OUTCOME | {"deal_breakers": {"size": SIZE}}
    claim = {"id": "size", "item": "size", "kind": "deal_breaker", "claim": "About 12,355."}
    for supported, go in ((True, 1), (False, 0)):
        cc = {"claims": [claim], "verdicts": [{"id": "size", "supported": supported}]}
        found = [x for x in reasons(cc, E749_MATRIX, o)["go_ahead"] if x["item"] == "size"]
        assert len(found) == go


def test_a_reason_never_shows_a_bracketed_plural():
    o = {"reason": "0 proven client need(s), 1 proven service(s)."}
    v = make("Insufficient Evidence", 2, matrix=EMPTY, cc=None, o=UNPROVEN | o)
    [line] = [r["line"] for r in v["reasons"]["against"] if r["deciding"]]
    assert "no proven needs of Jollibee, 1 proven service of Middleby" in line


def test_one_count_of_searches_and_only_those_that_worked():
    failed = {"action": "search", "status": "error"}
    unread = {"action": "read_page", "status": "done", "summary": "the page had no readable text"}
    steps = [RESEARCH["steps"][0], RESEARCH["steps"][1], failed, unread]
    r = RESEARCH | {"steps": steps, "added": [], "usage": {"searches": 2, "page_reads": 2}}
    own = E749_MATRIX | {"needs": E749_MATRIX["needs"][:2]}  # none found by the Researcher
    v = make(matrix=own, a={"research": r})
    [line] = [x["line"] for x in v["agents"]["rows"] if x["key"] == "researcher"]
    [step] = [s for s in v["steps"] if s["key"] == "looked"]
    assert line == "Ran 1 search and read 1 page."
    assert step["lines"][0] == "1 search and 1 page read."
    v = make(a={"research": r | {"steps": [failed]}})
    [line] = [x["line"] for x in v["agents"]["rows"] if x["key"] == "researcher"]
    assert line == "Ran no searches and read no pages."


def test_no_sentence_counts_zero():
    """Everything that can be counted, at zero."""
    none = {"needs": [], "services": [], "timing": {"signals": []}}
    a = {"research": RESEARCH | {"steps": [], "added": []}, "outreach": {"decision_makers": []},
         "review": {"review_status": "completed", "accepted": [], "rejected": []}}  # fmt: skip
    cc = {"claims": E749_CC["claims"], "verdicts": [
        {"id": c["id"], "supported": False} for c in E749_CC["claims"]]}  # fmt: skip
    zero = {"reason": "0 proven client need(s), 0 proven service(s)."}
    o = E749_OUTCOME | {"outcome": "Insufficient Evidence", "rule": 2} | UNPROVEN | zero
    views = [
        build(x | a, "Jollibee", "Middleby", counts={})
        for x in (
            {"need_matrix": none, "outcome": o, "cross_check": None},
            {"need_matrix": E749_MATRIX, "outcome": E749_OUTCOME, "cross_check": cc},
            {"need_matrix": E749_MATRIX, "outcome": E749_OUTCOME, "cross_check": {"claims": []}},
            {"need_matrix": E749_MATRIX | {"services": []}, "outcome": E749_OUTCOME},
        )
    ]
    texts = [t for v in views for t in _texts(v)]
    assert [t for t in texts if re.search(r"(?<![\d,.:])0(?![\d,.]*\d)", t)] == []
    assert any("No needs found in them." in t for t in texts)


def _texts(x):
    if isinstance(x, dict):
        return [t for v in x.values() for t in _texts(v)]
    if isinstance(x, list):
        return [t for v in x for t in _texts(v)]
    return [x] if isinstance(x, str) else []


def test_a_name_ending_in_s():
    v = build({"need_matrix": E749_MATRIX, "outcome": E749_OUTCOME, "cross_check": E749_CC},
              "Acme", "FlameX Foods")  # fmt: skip
    assert v["steps"][0]["lines"][0] == (
        "Read FlameX Foods\u2019 documents and Acme\u2019s public record."
    )


def test_plain_questions_and_old_ones_never_repeat_a_meaning():
    reqs = [
        {"id": f"R{n}", "statement": s, "level": "mandatory", "status": "unknown", "gating": "open"}
        for n, s in enumerate(["Suppliers must do business lawfully", "Halal certification", ""], 1)
    ]
    matrix = E749_MATRIX | {"requirements": [
        {**r, "standard": "ISO 22000" if r["id"] == "R2" else None} for r in reqs]}  # fmt: skip
    v = make(matrix=matrix, o={"requirements": reqs, "gaps": []})
    asked = [q["question"] for q in v["questions"]]
    assert asked == [
        "Do your suppliers have to do business lawfully, and what proof do you need?",
        "What do you need to see from suppliers on ISO 22000?",
        "What do you need to see from a new supplier?",
    ]
    lines = [q["meaning"] for q in v["questions"] if q["meaning"]]
    assert lines[0] == "Shows what you must prove to become a supplier."
    assert len(lines) == len(set(lines)) >= 2
    old = [{"about": "a", "question": f"Old {n}?", "open_item": "gone"} for n in (1, 2)]
    v = make(a={"outreach": {"first_call_questions": old}})
    assert [q["meaning"] for q in v["questions"]] == ["Fills a gap in the evidence.", None]


# ── the API ──


def saved(repo, org="Jollibee", status="awaiting_approval", **arts):
    run_id = repo.create_run(org, "Middleby")
    base = {"need_matrix": E749_MATRIX, "outcome": E749_OUTCOME, "cross_check": E749_CC,
            "pipeline": {"outcome": E749_OUTCOME, "outreach": {"drafted": True, "roles": ["COO"]}},
            "outreach": {"decision_makers": [{"role_title": "COO", "emails": []}]},
            "contacts": {"status": "found", "email": "info@jollibee.example"},
            "result_lines": {"outcome": "Qualify Further", "parts": {"headline": {
                "headline": "A clear need", "why": "Written why.", "outcome": "Qualify Further"}}}}  # fmt: skip
    for kind, data in (base | arts).items():
        repo.save_artifact(run_id, kind, data)
    repo.update_run(run_id, status=status)
    return run_id


def test_the_result_and_the_latest_finished_one(client, repo):  # noqa: F811
    old = saved(repo)
    new = saved(repo, org="  JOLLIBEE ")
    saved(repo, status="failed")
    body = client.get(f"/api/runs/{old}", headers=H).get_json()["result"]
    assert body["headline"] == "A clear need" and body["latest"]["run_id"] == new
    assert body["latest"]["outcome"] == "Qualify Further" and body["latest"]["created_at"]
    assert client.get(f"/api/runs/{new}", headers=H).get_json()["result"]["latest"] is None


@pytest.mark.parametrize("status", ["stopped", "failed", "running"])
def test_no_result_without_a_finished_analysis(client, repo, status):  # noqa: F811
    run_id = saved(repo, status=status)
    r = client.get(f"/api/runs/{run_id}", headers=H)
    assert r.get_json()["result"] is None and "A clear need" not in r.get_data(as_text=True)


def test_drafts_and_contacts_are_for_signed_in_people_only(client, repo):  # noqa: F811
    run_id = saved(repo)
    repo.set_public_sample(run_id, True)
    assert client.get(f"/api/runs/{run_id}/outreach").status_code == 401
    shown = client.get(f"/api/runs/{run_id}").get_data(as_text=True)
    assert "A clear need" in shown  # the result itself is public
    assert "info@jollibee.example" not in shown and "COO" not in shown
    body = client.get(f"/api/runs/{run_id}/outreach", headers=H).get_json()
    assert body["contacts"]["email"] == "info@jollibee.example" and body["decision_makers"]


def test_the_lists_use_the_written_why(client, repo):  # noqa: F811
    run_id = saved(repo)
    old = saved(repo, org="Older", result_lines=None)
    rows = {r["run_id"]: r for r in client.get("/api/runs", headers=H).get_json()["runs"]}
    assert rows[run_id]["why"] == "Written why." and rows[old]["why"] is None
    assert rows[old]["outcome_reason"] == E749_OUTCOME["reason"]


def test_an_analysis_from_before_outcomes_says_not_recorded():
    v = build({"scoring": {"score": 1}}, "Acme", "")
    assert v["outcome"] is None and v["steps"] == [] and v["questions"] == []
    assert {a["answer"] for a in v["answers"]} == {"Not recorded"}
    assert v["evidence"]["lines"][0] == "A score was not recorded."
    assert {r["line"] for r in v["agents"]["rows"]} == {None}  # never "0 services"
