"""Characterization tests: pin the legacy review arithmetic before changing it."""

import pytest

from autogen_bridge import _normalise_breakdown, apply_deterministic_rescore, extract_json_block

FULL = {
    "target_priority_demands": 0.25,
    "target_size_fit": 0.05,
    "target_financial_stability": 0.05,
    "target_regulatory_constraints": 0.02,
    "target_risk_profile": 0.01,
    "target_long_term_potential": 0.02,
}


def test_extract_json_block_strips_fences():
    assert extract_json_block('```json\n{"findings": []}\n```') == {"findings": []}
    assert extract_json_block('noise {"a": 1} tail') == {"a": 1}
    assert extract_json_block("no json here") is None
    assert extract_json_block("") is None


def test_normalise_breakdown_reads_weighted_score():
    assert _normalise_breakdown({"x": {"weighted_score": 0.07, "weight": 0.1}, "y": 0.2}) == {
        "x": 0.07,
        "y": 0.2,
    }


def test_rescore_increase_and_decrease_by_ten_points():
    r = apply_deterministic_rescore(
        FULL,
        [("target_size_fit", "increase", "r"), ("target_priority_demands", "decrease", "r")],
    )
    assert r["reasoning_breakdown"]["target_size_fit"] == pytest.approx(0.15)
    assert r["reasoning_breakdown"]["target_priority_demands"] == pytest.approx(0.15)
    assert r["score"] == pytest.approx(0.40)
    assert r["proceed"] is False
    assert sorted(r["reviewed_dimensions"]) == ["target_priority_demands", "target_size_fit"]


def test_rescore_clamps_to_weight_and_zero():
    r = apply_deterministic_rescore(
        FULL,
        [
            ("target_financial_stability", "increase", "r"),
            ("target_risk_profile", "decrease", "r"),
        ],
    )
    assert r["reasoning_breakdown"]["target_financial_stability"] == pytest.approx(0.1)
    assert r["reasoning_breakdown"]["target_risk_profile"] == 0.0


def test_rescore_ignores_unknown_and_repeated_dimensions():
    r = apply_deterministic_rescore(
        FULL,
        [
            ("made_up", "increase", "r"),
            ("target_size_fit", "increase", "r"),
            ("target_size_fit", "increase", "again"),
        ],
    )
    assert r["reasoning_breakdown"]["target_size_fit"] == pytest.approx(0.15)
    assert r["reviewed_dimensions"] == ["target_size_fit"]
