"""Rubric 5 (owner, 2026-12-27, decision 0016): only a mandatory requirement that names
something specific and checkable can block the outcome. A generic conduct clause is shown
as "Confirm in the contract". Code decides from the verified quote; no LLM."""

import copy
from pathlib import Path

import pytest

from edge.needs import build_need_matrix, clause_kind
from edge.outcome import PURSUE, QUALIFY, RUBRIC_VERSION, decide
from edge.sentences import sentence_spans
from tests.test_api_public import H, client  # noqa: F401
from tests.test_requirements import COMPANY, SELLER, TODAY, check

ORG = "Acme Insurance Group"
CLIENT = (
    "We need a managed analytics platform for our claims teams. "  # 1
    "Suppliers must do business lawfully and ethically. "  # 2 generic
    "Every vendor must carry professional liability insurance of 5 million dollars. "  # 3
    "Suppliers must comply with all applicable laws and hold SOC 2 Type II. "  # 4 mixed
    "Suppliers must comply with all applicable requirements. "  # 5 unclear
    "We employ 4,000 people. "  # 6
    "A vendor selection starts in January 2027. "  # 7
    "Acme Insurance Group suppliers must act with integrity at all times. "  # 8 generic
    "All customer data must stay in India. "  # 9 location
    "Suppliers must deliver within 48 hours. "  # 10 delivery time
    "Vendors must source only from approved farms and act ethically."  # 11 mixed, no figure
)
SOURCES = {"client_doc:c": CLIENT, "principal_doc:p": SELLER}
NEED = {"id": "N1", "statement": "A managed analytics platform", "kind": "stated_priority",
        "source_id": "client_doc:c", "sentences": [1]}  # fmt: skip
MATCH = [{"need_id": "N1", "service_id": "S1", "label": "Direct", "reason": "same"}]


def req(id_, sentence, standard=None, level="mandatory"):
    return {"id": id_, "statement": f"requirement {id_}", "standard": standard,
            "level": level, "scope": "all", "source_id": "client_doc:c",
            "sentences": [sentence]}  # fmt: skip


def matrix(*reqs, checks=(), org=ORG, sources=SOURCES, company=COMPANY, need=NEED):
    return build_need_matrix(
        company,
        {
            "needs": [need],
            "requirements": list(reqs),
            "facts": [
                {
                    "kind": "employees",
                    "value": "4,000 people",
                    "source_id": "client_doc:c",
                    "sentences": [6],
                }
            ],
            "timing_signals": [
                {
                    "statement": "Vendor selection",
                    "date": "2027-01",
                    "source_id": "client_doc:c",
                    "sentences": [7],
                }
            ],
        },  # fmt: skip
        MATCH,
        sources,
        today=TODAY,
        requirement_checks=list(checks),
        org=org,
    )


def run(m):
    return decide(m, {"client_doc", "principal_doc"}, set())


def row(o, rid):
    return next(r for r in o["requirements"] if r["id"] == rid)


# ── the classifier ──


@pytest.mark.parametrize(
    ("quote", "kind"),
    [
        ("Suppliers must do business lawfully and ethically.", "generic"),
        ("Suppliers must comply with all applicable laws and regulations.", "generic"),
        ("Vendors must follow the Supplier Code of Conduct.", "generic"),
        ("Partners must act with integrity and avoid bribery.", "generic"),
        ("Partners must avoid bribery and file audited accounts.", "specific"),
        ("Every vendor must carry liability insurance of 5 million dollars.", "specific"),
        ("Suppliers must hold a valid food-handling licence.", "specific"),
        ("All customer data must stay in India.", "specific"),
        ("Suppliers must have capacity for 5,000 locations.", "specific"),
        ("Suppliers must comply with all applicable laws and hold SOC 2 Type II.", "specific"),
        ("Vendors must source only from approved farms and act ethically.", "specific"),
        ("Suppliers must comply with all applicable requirements.", "unclear"),
        ("", "unclear"),
    ],
)
def test_clause_kind(quote, kind):
    assert clause_kind(quote)["kind"] == kind


def test_the_words_that_keep_a_clause_blocking_are_recorded():
    out = clause_kind("Suppliers must comply with all applicable laws and hold SOC 2 Type II.")
    assert out == {"kind": "specific", "words": ["hold", "soc", "2", "type", "ii"]}


def test_the_clients_own_name_does_not_make_a_clause_specific():
    quote = "Acme Insurance Group suppliers must act with integrity at all times."
    assert clause_kind(quote, ORG)["kind"] == "generic"
    assert clause_kind(quote)["kind"] == "specific"  # without the name, "acme" is unlisted


# ── the outcome ──


def test_without_requirements_this_matrix_is_pursue():
    assert run(matrix())["outcome"] == PURSUE


def test_a_generic_clause_is_shown_to_confirm_in_the_contract_and_does_not_block():
    o = run(matrix(req("R1", 2), req("R2", 8)))
    assert o["rubric_version"] == RUBRIC_VERSION == "5"
    assert (o["outcome"], o["rule"]) == (PURSUE, 6)
    for rid in ("R1", "R2"):
        r = row(o, rid)
        assert (r["status"], r["gating"], r["contract"]) == ("unknown", "none", True)
        assert r["clause"]["kind"] == "generic"
    [gap] = [g for g in o["gaps"] if g.get("id") == "R1"]
    assert gap["contract"] is True
    assert gap["text"].startswith("R1 (Confirm in the contract: a general conduct clause")


@pytest.mark.parametrize(
    ("sentence", "kind"),
    [(3, "specific"), (4, "specific"), (5, "unclear"), (9, "specific"), (10, "specific"),
     (11, "specific")],
)  # fmt: skip
def test_specific_mixed_and_unclear_clauses_still_block(sentence, kind):
    standard = "SOC 2 Type II" if sentence == 4 else None
    o = run(matrix(req("R1", sentence, standard)))
    r = row(o, "R1")
    assert r["clause"]["kind"] == kind
    assert (r["gating"], r["contract"]) == ("open", False)
    assert (o["outcome"], o["rule"]) == (QUALIFY, 4)


def test_a_generic_clause_the_seller_is_known_not_to_meet_keeps_todays_behaviour():
    m = matrix(req("R1", 2))
    m["requirements"][0]["status"] = "not_met"  # as if the seller said it does not
    o = run(m)
    r = row(o, "R1")
    assert (r["gating"], r["contract"]) == ("deal_breaker", False)
    assert o["rule"] == 1


def test_a_preferred_generic_clause_is_not_marked_for_the_contract():
    r = row(run(matrix(req("R1", 2, level="preferred"))), "R1")
    assert (r["gating"], r["contract"]) == ("none", False)


def test_a_requirement_stored_without_a_clause_kind_blocks_as_before():
    m = matrix(req("R1", 2))
    old = copy.deepcopy(m)
    del old["requirements"][0]["clause"]
    assert run(old)["rule"] == 4 and run(m)["rule"] == 6


# ── Burger King's own requirements (inputs/burger_king.txt) still block ──
BK = (Path(__file__).resolve().parent.parent / "inputs" / "burger_king.txt").read_text(
    encoding="utf-8"
)


def _bk_sentence(start: str) -> int:
    for i, (a, b) in enumerate(sentence_spans(BK), 1):
        if BK[a:b].startswith(start):
            return i
    raise AssertionError(start)


def test_burger_kings_specific_requirements_still_block():
    sources = {"client_doc:c": BK, "principal_doc:p": SELLER}
    supply = _bk_sentence("Burger King's supply chain requires partners")
    rules = _bk_sentence("The company operates under complex regulatory frameworks")
    reqs = [
        {**req("R1", supply), "statement": "Serve at least 5,000 locations, 72-hour delivery"},
        {**req("R2", rules, "Halal certification"), "statement": "Halal certification",
         "scope": "part"},
        {**req("R3", rules, "FDA/USDA"), "statement": "FDA/USDA compliance in the US"},
    ]  # fmt: skip
    need = {**NEED, "sentences": [1]}
    m = matrix(*reqs, org="Burger King", sources=sources, need=need,
               checks=[check("R1", "Unknown"), check("R2", "Unknown"), check("R3", "Unknown")])  # fmt: skip
    assert [r["id"] for r in m["requirements"]] == ["R1", "R2", "R3"]
    o = run(m)
    for rid in ("R1", "R2", "R3"):
        r = row(o, rid)
        assert r["clause"]["kind"] == "specific", rid
        assert (r["gating"], r["contract"]) == ("open", False), rid
    assert row(o, "R1")["clause"]["words"] == [
        "supply", "chain", "capable", "serving", "least", "5", "000", "locations"]  # fmt: skip
    assert (o["outcome"], o["rule"]) == (QUALIFY, 4)


# ── old runs keep their stored outcome ──


def test_an_old_run_keeps_its_stored_outcome_and_rubric_version(client, repo):  # noqa: F811
    run_id = repo.create_run("Jollibee")
    stored = {"rubric_version": "4", "outcome": QUALIFY, "rule": 4,
              "reason": "Mandatory supplier requirement(s) unresolved: R1 (unknown).",
              "requirements": [{"id": "R1", "statement": "Suppliers must do business lawfully",
                                "level": "mandatory", "status": "unknown", "gating": "open"}]}  # fmt: skip
    repo.save_artifact(run_id, "outcome", stored)
    repo.save_artifact(run_id, "need_matrix", {"needs": [], "requirements": []})
    body = client.get(f"/api/runs/{run_id}", headers=H).get_json()
    assert body["outcome"] == stored
    assert repo.get_artifact(run_id, "outcome") == stored
