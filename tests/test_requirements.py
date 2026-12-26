"""Supplier requirements (rubric 4, owner 2026-12-26): conditions a supplier must meet,
checked against the seller's own statements apart from service needs. Any industry and
country: the examples are deliberately not food. No LLM."""

from datetime import date

import pytest

from edge.needs import SELF_DECLARED, build_need_matrix, names_standard
from edge.outcome import DO_NOT_PURSUE, PURSUE, QUALIFY, decide

CLIENT = (
    "We need a managed analytics platform for our claims teams. "
    "Every vendor must hold SOC 2 Type II. "
    "All customer data must stay in India. "
    "ISO 27701 certification is preferred. "
    "We employ 4,000 people. "
    "A vendor selection starts in January 2027."
)
SELLER = (
    "We run a managed analytics platform for insurers. "
    "We hold SOC 2 Type II and ISO 27001 certification. "
    "Our data centres are in Germany and Ireland only. "
    "We are working towards an India data region, expected in Q3 2027."
)
SOURCES = {"client_doc:c": CLIENT, "principal_doc:p": SELLER}
TODAY = date(2026, 12, 26)


def req(id_, sentence, standard, level="mandatory", scope="all"):
    return {
        "id": id_,
        "statement": f"requirement {id_}",
        "standard": standard,
        "level": level,
        "scope": scope,
        "source_id": "client_doc:c",
        "sentences": [sentence],
    }


def cred(id_, sentence, kind):
    return {
        "id": id_,
        "statement": f"credential {id_}",
        "kind": kind,
        "source_id": "principal_doc:p",
        "sentences": [sentence],
    }


COMPANY = {
    "services": [
        {
            "id": "S1",
            "statement": "Managed analytics",
            "source_id": "principal_doc:p",
            "sentences": [1],
        }
    ],
    "credentials": [
        cred("K1", 2, "held"),
        cred("K2", 3, "not_held"),
        cred("K3", 4, "planned"),
    ],
}


def client(*reqs, needs=None):
    return {
        "needs": needs
        if needs is not None
        else [
            {
                "id": "N1",
                "statement": "A managed analytics platform",
                "kind": "stated_priority",
                "source_id": "client_doc:c",
                "sentences": [1],
            }
        ],
        "requirements": list(reqs),
        "facts": [
            {
                "kind": "employees",
                "value": "4,000 people",
                "source_id": "client_doc:c",
                "sentences": [5],
            }
        ],
        "timing_signals": [
            {
                "statement": "Vendor selection",
                "date": "2027-01",
                "source_id": "client_doc:c",
                "sentences": [6],
            }
        ],
    }


MATCH = [{"need_id": "N1", "service_id": "S1", "label": "Direct", "reason": "same"}]


def matrix(reqs, checks, needs=None):
    return build_need_matrix(
        COMPANY,
        client(*reqs, needs=needs),
        MATCH,
        SOURCES,
        today=TODAY,
        requirement_checks=checks,
    )


def check(rid, status, kid=None):
    return {"requirement_id": rid, "status": status, "credential_id": kid, "reason": "r"}


def run(m, disputed=()):
    return decide(m, {"client_doc", "principal_doc"}, set(), set(disputed))


def status(m, rid):
    return next(r for r in m["requirements"] if r["id"] == rid)


# ── verification ─────────────────────────────────────────────────────────────


def test_a_met_requirement_is_self_declared_with_the_sellers_quote():
    m = matrix([req("R1", 2, "SOC 2 Type II")], [check("R1", "Met", "K1")])
    r = status(m, "R1")
    assert (r["status"], r["basis"], r["credential_id"]) == ("met", SELF_DECLARED, "K1")
    assert r["credential_quote_parts"] == ["We hold SOC 2 Type II and ISO 27001 certification."]
    assert m["credentials"][0]["basis"] == SELF_DECLARED


def test_one_standard_is_never_taken_for_another():
    # The client asks for ISO 27701; the seller holds ISO 27001.
    m = matrix([req("R1", 4, "ISO 27701", level="preferred")], [check("R1", "Met", "K1")])
    r = status(m, "R1")
    assert r["status"] == "unknown" and "does not name ISO 27701" in r["reason"]
    assert not names_standard("ISO 27701", "ISO 27001") and names_standard("soc 2", "SOC-2")


def test_silence_is_unknown_never_not_met():
    m = matrix([req("R1", 2, "SOC 2 Type II")], [])
    r = status(m, "R1")
    assert (r["status"], r["checked_by"]) == ("unknown", "code")


def test_not_met_needs_a_not_held_or_planned_statement():
    m = matrix([req("R1", 3, None)], [check("R1", "Not met", "K1")])  # K1 is 'held'
    assert status(m, "R1")["status"] == "unknown"
    m = matrix([req("R1", 3, None)], [check("R1", "Not met", "K2")])
    assert (status(m, "R1")["status"], status(m, "R1")["plan"]) == ("not_met", False)
    m = matrix([req("R1", 3, None)], [check("R1", "Not met", "K3")])
    assert (status(m, "R1")["status"], status(m, "R1")["plan"]) == ("not_met", True)


def test_a_standard_not_in_the_clients_own_words_is_dropped():
    m = matrix([req("R1", 2, "HIPAA")], [])
    assert m["requirements"] == []
    assert {"item": "requirement", "id": "R1", "reason": "standard_not_in_quote"} in m["dropped"]


def test_a_need_naming_a_requirement_is_dropped_so_it_never_counts_as_direct():
    needs = [
        {
            "id": "N1",
            "statement": "A SOC 2 Type II vendor",
            "kind": "stated_priority",
            "source_id": "client_doc:c",
            "sentences": [2],
        }
    ]
    m = matrix([req("R1", 2, "SOC 2 Type II")], [check("R1", "Met", "K1")], needs=needs)
    assert m["needs"] == []
    assert any(d["reason"] == "is_a_requirement" and d["id"] == "N1" for d in m["dropped"])
    assert run(m)["outcome"] != PURSUE


# ── outcome ──────────────────────────────────────────────────────────────────


def test_all_mandatory_requirements_met_leaves_pursue():
    m = matrix([req("R1", 2, "SOC 2 Type II")], [check("R1", "Met", "K1")])
    r = run(m)
    assert (r["outcome"], r["rule"]) == (PURSUE, 6)
    assert r["requirements"][0]["gating"] == "none"


def test_mandatory_whole_deal_not_met_without_a_plan_is_do_not_pursue():
    m = matrix([req("R1", 3, None)], [check("R1", "Not met", "K2")])
    r = run(m)
    assert (r["outcome"], r["rule"]) == (DO_NOT_PURSUE, 1)
    assert "supplier requirement R1 not met" in r["reason"]
    assert [c["outcome"] for c in r["could_change"]] == [PURSUE]  # if the seller meets it


@pytest.mark.parametrize(
    "scope,kid,why",
    [("part", "K2", "not met for part of the deal"), ("all", "K3", "not met, plan stated")],
)
def test_not_met_with_a_plan_or_for_part_of_the_deal_is_qualify_further(scope, kid, why):
    m = matrix([req("R1", 3, None, scope=scope)], [check("R1", "Not met", kid)])
    r = run(m)
    assert (r["outcome"], r["rule"]) == (QUALIFY, 4)
    assert any(g["kind"] == "requirement" and why in g["text"] for g in r["gaps"])


def test_unknown_mandatory_is_qualify_further_and_both_ways_are_shown():
    m = matrix([req("R1", 2, "SOC 2 Type II")], [])
    r = run(m)
    assert (r["outcome"], r["rule"]) == (QUALIFY, 4)
    assert "Mandatory supplier requirement(s) unresolved: R1 (unknown)" in r["reason"]
    assert [(c["if"], c["outcome"]) for c in r["could_change"]] == [
        ("the seller is found to meet R1", PURSUE),
        ("the seller is found not to meet R1, with no plan", DO_NOT_PURSUE),
    ]


def test_preferred_requirements_are_shown_but_never_gate():
    m = matrix([req("R1", 4, "ISO 27701", level="preferred")], [])
    r = run(m)
    assert r["outcome"] == PURSUE
    assert any("preferred, unknown; does not gate" in g["text"] for g in r["gaps"])


def test_a_disputed_requirement_is_unresolved():
    m = matrix([req("R1", 2, "SOC 2 Type II")], [check("R1", "Met", "K1")])
    r = run(m, disputed={"R1"})
    assert (r["outcome"], r["rule"]) == (QUALIFY, 4)
    assert r["requirements"][0]["status"] == "disputed"


def test_review_and_cross_check_cover_requirements():
    from edge.crosscheck import build_claims
    from edge.review import challengeable

    met = matrix([req("R1", 2, "SOC 2 Type II")], [check("R1", "Met", "K1")])
    not_met = matrix([req("R1", 3, None)], [check("R1", "Not met", "K2")])
    assert "R1" in challengeable(met, run(met))["skeptic"]
    assert "R1" in challengeable(not_met, run(not_met))["advocate"]
    claims = {c.id: c for c in build_claims(met, run(met), None, SOURCES)}
    assert claims["R1"].claim.startswith("The client requires this of its suppliers (mandatory)")
    seller = claims["R1:seller"]
    assert "meets exactly this: SOC 2 Type II" in seller.claim
    assert seller.evidence[0].source_id == "principal_doc:p"
