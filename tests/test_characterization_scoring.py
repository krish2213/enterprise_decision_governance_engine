"""Characterization of the legacy calculate_relevance_score (embedding model faked)."""

import pytest

from tests.fakes import KeywordEmbeddings

COMPANY = {
    "principal_problem_domain": "alpha",
    "principal_company_services": "alpha",
    "financial_stability_indicator": "gamma",
    "minimum_engagement_size": "beta",
    "operational_scale_capacity": "beta",
    "regulatory_exposure": "delta",
    "risk_tolerance_profile": "epsilon",
    "long_term_positioning": "zeta",
}
CLIENT = {
    "target_priority_demands": "alpha",
    "target_size_fit": "beta",
    "target_financial_stability": "gamma",
    "target_regulatory_constraints": "delta",
    "target_risk_profile": "epsilon",
    "target_long_term_potential": "zeta",
}


@pytest.fixture
def mcp(monkeypatch):
    import mcp_server
    from edge.embeddings import set_embedder

    set_embedder(KeywordEmbeddings())
    yield mcp_server
    set_embedder(None)


def test_perfect_match_scores_one(mcp):
    r = mcp.calculate_relevance_score(COMPANY, CLIENT)
    assert r["score"] == pytest.approx(1.0)
    assert r["proceed"] is True  # was numpy.bool_ in v1; now a plain bool
    assert r["reasoning_breakdown"]["target_priority_demands"]["weight"] == 0.4


def test_missing_field_is_insufficient_evidence_not_030(mcp):
    # v1 replaced a missing field with a fixed similarity of 0.30 (score 0.86 here).
    client = dict(CLIENT, target_size_fit="not_available")
    r = mcp.calculate_relevance_score(COMPANY, client)
    dim = r["reasoning_breakdown"]["target_size_fit"]
    assert dim["status"] == "insufficient_evidence"
    assert dim["cosine_similarity"] is None
    assert r["score"] == pytest.approx(1.0)
    assert r["insufficient_dimensions"] == ["target_size_fit"]


def test_missing_company_side_is_insufficient(mcp):
    company = dict(COMPANY, regulatory_exposure="not_available")
    r = mcp.calculate_relevance_score(company, CLIENT)
    assert r["reasoning_breakdown"]["target_regulatory_constraints"]["status"] == (
        "insufficient_evidence"
    )


def test_embedding_failure_is_a_failed_dimension(mcp, monkeypatch):
    def boom(_text):
        raise RuntimeError("model down")

    monkeypatch.setattr(mcp, "get_embedding", boom)
    r = mcp.calculate_relevance_score(COMPANY, CLIENT)
    assert r["status"] == "insufficient_evidence"
    assert set(r["failed_dimensions"]) == set(r["reasoning_breakdown"])
    assert r["score"] is None
