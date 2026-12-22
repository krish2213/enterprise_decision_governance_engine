import pytest

from edge.scoring import INSUFFICIENT, WEIGHTS, combine_dimensions, is_missing


def full(v=1.0):
    return {d: v for d in WEIGHTS}


def test_is_missing():
    for t in [
        None,
        "",
        "  ",
        "not_available",
        "Not_Available",
        "N/A",
        "unknown",
        "not_available — timeout",
        "none",
    ]:
        assert is_missing(t), t
    assert not is_missing("18,000 locations")


def test_full_coverage_matches_legacy_weighted_mean():
    sims = full(0.5)
    sims["target_priority_demands"] = 1.0
    r = combine_dimensions(sims)
    assert r["status"] == "scored"
    assert r["score"] == pytest.approx(0.4 * 1.0 + 0.6 * 0.5)
    assert r["coverage"] == pytest.approx(1.0)
    assert r["proceed"] is True
    assert r["insufficient_dimensions"] == []


def test_missing_dimension_is_insufficient_not_030():
    sims = full(1.0)
    sims["target_size_fit"] = None
    r = combine_dimensions(sims)
    dim = r["reasoning_breakdown"]["target_size_fit"]
    assert dim["status"] == INSUFFICIENT
    assert dim["cosine_similarity"] is None and dim["weighted_score"] is None
    assert r["insufficient_dimensions"] == ["target_size_fit"]
    # score is over evidenced dimensions only; no 0.30 placeholder anywhere
    assert r["score"] == pytest.approx(1.0)
    assert r["coverage"] == pytest.approx(0.8)
    assert r["status"] == "scored"


def test_missing_priority_demands_makes_whole_result_insufficient():
    sims = full(1.0)
    sims["target_priority_demands"] = None
    r = combine_dimensions(sims)
    assert r["status"] == INSUFFICIENT
    assert r["proceed"] is False


def test_low_coverage_is_insufficient():
    sims = {d: None for d in WEIGHTS}
    sims["target_priority_demands"] = 0.9
    r = combine_dimensions(sims)  # coverage 0.4 < 0.6
    assert r["status"] == INSUFFICIENT
    assert r["proceed"] is False


def test_no_evidence_at_all_has_no_score():
    r = combine_dimensions({d: None for d in WEIGHTS})
    assert r["status"] == INSUFFICIENT
    assert r["score"] is None
    assert r["proceed"] is False


def test_failed_dimension_is_reported_as_failed():
    sims = full(1.0)
    sims["target_risk_profile"] = None
    r = combine_dimensions(sims, errors={"target_risk_profile": "embedding failed"})
    d = r["reasoning_breakdown"]["target_risk_profile"]
    assert d["status"] == "failed" and d["error"] == "embedding failed"
    assert r["failed_dimensions"] == ["target_risk_profile"]


def test_proceed_is_plain_bool():
    assert type(combine_dimensions(full(0.9))["proceed"]) is bool


def test_insufficient_result_has_no_headline_score_only_a_labelled_partial():
    """E1 run 8293f485: 0.933 over a few dimensions read like a verdict. When the
    result is insufficient, `score` is None; the partial mean is kept under its own
    name with how many dimensions it covers."""
    sims = {d: None for d in WEIGHTS}
    sims["target_size_fit"] = 0.9
    sims["target_risk_profile"] = 1.0
    r = combine_dimensions(sims)
    assert r["status"] == INSUFFICIENT and r["score"] is None
    assert r["partial_score"] == pytest.approx(0.933, abs=1e-3)
    assert r["scored_dimensions"] == 2 and r["total_dimensions"] == len(WEIGHTS)


def test_scored_result_has_no_partial_score():
    r = combine_dimensions(full(0.8))
    assert r["score"] == pytest.approx(0.8) and r["partial_score"] is None
    assert r["scored_dimensions"] == len(WEIGHTS)


def test_final_report_accepts_an_insufficient_run_without_scores():
    from model_schemas import FinalCompatibilityReport

    fields = {k: "x" for k in FinalCompatibilityReport.model_fields}
    fields.update(
        initial_score=None,
        reviewed_score=None,
        reviewed_dimensions=[],
        reasoning_breakdown={},
    )
    r = FinalCompatibilityReport(**fields)
    assert r.initial_score is None and r.reviewed_score is None
