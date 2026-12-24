"""Every dimension through score_contexts, with evidence gating (fake embedder)."""

import pytest

from edge.scoring import INSUFFICIENT, reconcile, score_contexts
from tests.fakes import KeywordEmbeddings

SOURCES = {
    "p1": "We help restaurant chains with alpha supply chain consolidation. Minimum 500 locations. "
    "Moderate risk appetite. Certified ISO 22000 and FDA.",
    "c1": "The client wants alpha vendor consolidation. It runs 18,000 locations. "
    "Finances are strong. Risk is moderate. Subject to FDA and Halal. Expanding into new markets.",
}


def pc(dim, quote, side="principal", sid="p1"):
    return {"dimension": dim, "side": side, "statement": "s", "source_id": sid, "quote": quote}


def cc(dim, quote):
    return pc(dim, quote, side="client", sid="c1")


COMPANY = {
    "principal_problem_domain": "alpha supply chain",
    "principal_company_services": "alpha consolidation",
    "profile": {
        "minimum_client_scale": {"locations": 500},
        "risk_tolerance": "moderate",
        "regulatory_frameworks": ["ISO 22000", "FDA"],
    },
    "claims": [
        pc("target_priority_demands", "alpha supply chain consolidation"),
        pc("target_size_fit", "Minimum 500 locations"),
        pc("target_risk_profile", "moderate risk appetite"),
        pc("target_regulatory_constraints", "ISO 22000 and FDA"),
    ],
}
CLIENT = {
    "target_priority_demands": "alpha vendor consolidation",
    "profile": {
        "scale": {"locations": 18000},
        "financial_health": "strong",
        "risk_level": "moderate",
        "regulatory_frameworks": ["FDA", "Halal"],
        "growth_outlook": "expanding",
    },
    "claims": [
        cc("target_priority_demands", "wants alpha vendor consolidation"),
        cc("target_size_fit", "18,000 locations"),
        cc("target_financial_stability", "finances are strong"),
        cc("target_risk_profile", "risk is moderate"),
        cc("target_regulatory_constraints", "FDA and Halal"),
        cc("target_long_term_potential", "Expanding into new markets"),
    ],
}


def run(company=COMPANY, client=CLIENT, sources=SOURCES):
    return score_contexts(company, client, sources, embedder=KeywordEmbeddings())


def test_all_dimensions_scored_with_expected_values():
    r = run()
    bd = r["reasoning_breakdown"]
    assert r["status"] == "scored"
    assert bd["target_priority_demands"]["cosine_similarity"] == pytest.approx(1.0)
    assert bd["target_priority_demands"]["method"] == "embedding"
    assert bd["target_size_fit"]["cosine_similarity"] == 1.0
    assert bd["target_size_fit"]["method"] == "rule"
    assert bd["target_financial_stability"]["cosine_similarity"] == 1.0
    assert bd["target_regulatory_constraints"]["cosine_similarity"] == 0.5
    assert bd["target_risk_profile"]["cosine_similarity"] == 1.0
    assert bd["target_long_term_potential"]["cosine_similarity"] == 1.0
    assert r["score"] == pytest.approx(0.4 + 0.2 + 0.1 + 0.05 + 0.1 + 0.1)
    assert r["evidence"]["failure_rate"] == 0.0


def test_reproducible_from_stored_inputs():
    assert run() == run()


def test_dimension_without_verified_claim_is_insufficient():
    client = dict(
        CLIENT, claims=[c for c in CLIENT["claims"] if c["dimension"] != "target_size_fit"]
    )
    bd = run(client=client)["reasoning_breakdown"]["target_size_fit"]
    assert bd["status"] == INSUFFICIENT
    assert "client" in bd["reason"]


def test_fabricated_quote_is_dropped_and_dimension_insufficient():
    claims = [c for c in CLIENT["claims"] if c["dimension"] != "target_financial_stability"]
    claims.append(cc("target_financial_stability", "record profits every year"))
    r = run(client=dict(CLIENT, claims=claims))
    assert r["reasoning_breakdown"]["target_financial_stability"]["status"] == INSUFFICIENT
    assert r["evidence"]["dropped"] == 1
    assert r["evidence"]["failure_rate"] == pytest.approx(1 / 10)


def test_all_claims_dropped_gives_insufficient_overall():
    r = run(sources={})
    assert r["status"] == INSUFFICIENT and r["score"] is None
    assert r["evidence"]["failure_rate"] == 1.0


def test_unknown_typed_value_is_insufficient_even_with_claim():
    client = dict(CLIENT, profile=dict(CLIENT["profile"], financial_health="unknown"))
    bd = run(client=client)["reasoning_breakdown"]["target_financial_stability"]
    assert bd["status"] == INSUFFICIENT and "unknown" in bd["reason"]


def test_legacy_contexts_without_claims_are_insufficient():
    r = run(company={"principal_problem_domain": "x"}, client={"target_priority_demands": "y"})
    assert r["status"] == INSUFFICIENT


def test_embedding_failure_marks_demand_failed():
    class Broken:
        def embed_query(self, t):
            raise RuntimeError("down")

    r = score_contexts(COMPANY, CLIENT, SOURCES, embedder=Broken())
    assert r["reasoning_breakdown"]["target_priority_demands"]["status"] == "failed"
    assert r["status"] == INSUFFICIENT


def test_reconcile_detects_and_overrides_mismatch():
    recomputed = run()
    final, mismatch = reconcile({"score": 0.99, "status": "scored", "proceed": True}, recomputed)
    assert final is recomputed
    assert mismatch["fields"] == ["score"] and mismatch["agent_score"] == 0.99


def test_reconcile_no_mismatch():
    recomputed = run()
    agent = {k: recomputed[k] for k in ("score", "status", "proceed")}
    assert reconcile(agent, recomputed)[1] is None


def test_reconcile_missing_agent_output():
    assert reconcile(None, run())[1]["fields"] == ["missing"]


def test_claims_citing_sentence_numbers_verify_and_score():
    """Sentence 1 of c1 is "The client wants alpha vendor consolidation."."""
    claims = [c for c in CLIENT["claims"] if c["dimension"] != "target_priority_demands"]
    claims.append(
        {
            "dimension": "target_priority_demands",
            "side": "client",
            "statement": "Burger King's priority is consolidation.",
            "source_id": "c1",
            "sentences": [1],
        }
    )
    r = run(client=dict(CLIENT, claims=claims))
    assert r["reasoning_breakdown"]["target_priority_demands"]["status"] == "scored"
    [c] = [v for v in r["evidence"]["verified_claims"] if v["sentences"] == [1]]
    assert c["quote"] == "The client wants alpha vendor consolidation."


def test_claim_under_an_unknown_dimension_is_dropped_not_ignored():
    claims = CLIENT["claims"] + [cc("target_financial_stability_indicator", "finances are strong")]
    r = run(client=dict(CLIENT, claims=claims))
    [d] = r["evidence"]["dropped_claims"]
    assert d["dimension"] == "target_financial_stability_indicator"
    assert d["reason"] == "unknown_dimension"
