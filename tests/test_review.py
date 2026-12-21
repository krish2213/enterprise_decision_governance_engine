import pytest

from edge.review import (
    apply_deterministic_rescore,
    finalize_review,
    normalise_breakdown,
    parse_findings,
)

FULL = {
    "target_priority_demands": 0.25,
    "target_size_fit": 0.05,
    "target_financial_stability": 0.05,
    "target_regulatory_constraints": 0.02,
    "target_risk_profile": 0.01,
    "target_long_term_potential": 0.02,
}
DIMS = set(FULL)


def test_parse_findings_valid_and_dedup():
    texts = [
        "chatter",
        '{"findings": [{"dimension": "target_size_fit", "direction": "increase", "reasoning": "r"},'
        ' {"dimension": "target_size_fit", "direction": "increase", "reasoning": "dup"},'
        ' {"dimension": "bogus", "direction": "increase", "reasoning": "x"}]}',
    ]
    findings, parsed = parse_findings(texts, DIMS)
    assert parsed is True
    assert findings == [("target_size_fit", "increase", "r")]


def test_parse_findings_nothing_parseable():
    findings, parsed = parse_findings(["I think the score is fine."], DIMS)
    assert findings == [] and parsed is False


def test_parse_findings_empty_list_is_a_valid_answer():
    findings, parsed = parse_findings(['{"findings": []}'], DIMS)
    assert findings == [] and parsed is True


def test_reviewer_error_is_failed_not_no_adjustments():
    r = finalize_review(0.4, FULL, [], parsed_any=False, error=RuntimeError("HTTP 500"))
    assert r["review_status"] == "failed"
    assert r["classification"] == "review_failed"
    assert "HTTP 500" in r["review_error"]
    assert "no adjustments" not in r["adjustment_reason"].lower()
    assert "not reviewed" in r["adjustment_reason"].lower()


def test_unparseable_reviewer_output_is_failed():
    r = finalize_review(0.4, FULL, [], parsed_any=False)
    assert r["review_status"] == "failed"
    assert "no parseable" in r["review_error"].lower()


def test_completed_review_without_findings_is_explicit():
    r = finalize_review(0.4, FULL, [], parsed_any=True)
    assert r["review_status"] == "completed"
    assert r["reviewed_score"] == 0.4
    assert r["classification"] == "do_not_proceed"
    assert r["review_error"] is None


def test_completed_review_with_findings_is_bounded():
    r = finalize_review(0.4, FULL, [("target_size_fit", "increase", "big")], parsed_any=True)
    assert r["review_status"] == "completed"
    assert r["reviewed_score"] == pytest.approx(0.5)
    assert r["reviewed_dimensions"] == ["target_size_fit"]


def test_max_change_is_configurable():
    r = apply_deterministic_rescore(FULL, [("target_size_fit", "increase", "r")], max_change=0.05)
    assert r["reasoning_breakdown"]["target_size_fit"] == pytest.approx(0.10)


def test_insufficient_dimension_cannot_be_adjusted_and_is_excluded():
    bd = {
        "target_priority_demands": {"status": "scored", "weighted_score": 0.4, "weight": 0.4},
        "target_size_fit": {
            "status": "insufficient_evidence",
            "weighted_score": None,
            "weight": 0.2,
        },
        "target_financial_stability": {"status": "scored", "weighted_score": 0.1, "weight": 0.1},
        "target_regulatory_constraints": {"status": "scored", "weighted_score": 0.1, "weight": 0.1},
        "target_risk_profile": {"status": "scored", "weighted_score": 0.1, "weight": 0.1},
        "target_long_term_potential": {"status": "scored", "weighted_score": 0.1, "weight": 0.1},
    }
    assert normalise_breakdown(bd)["target_size_fit"] is None
    r = apply_deterministic_rescore(bd, [("target_size_fit", "increase", "r")])
    assert r["reviewed_dimensions"] == []
    assert r["reasoning_breakdown"]["target_size_fit"] is None
    assert r["score"] == pytest.approx(1.0)  # 0.8 / 0.8 coverage


def test_invalid_direction_ignored():
    r = apply_deterministic_rescore(FULL, [("target_size_fit", "sideways", "r")])
    assert r["reviewed_dimensions"] == []


def test_insufficient_scoring_status_propagates_to_classification():
    r = finalize_review(0.9, FULL, [], parsed_any=True, scoring_status="insufficient_evidence")
    assert r["classification"] == "insufficient_evidence"
