"""Deterministic combination of per-dimension results into one compatibility score.

A dimension with no usable evidence is `insufficient_evidence`; it is excluded from
the weighted mean (never replaced by a placeholder value). The overall result is
`insufficient_evidence` when the demand-fit dimension is missing or when the
evidenced weight (coverage) is below MIN_COVERAGE.
"""

from __future__ import annotations

INSUFFICIENT = "insufficient_evidence"
SCORED = "scored"
FAILED = "failed"

WEIGHTS: dict[str, float] = {
    "target_priority_demands": 0.4,
    "target_size_fit": 0.2,
    "target_financial_stability": 0.1,
    "target_regulatory_constraints": 0.1,
    "target_risk_profile": 0.1,
    "target_long_term_potential": 0.1,
}
REQUIRED_DIMENSIONS = ("target_priority_demands",)
PROCEED_THRESHOLD = 0.6
MIN_COVERAGE = 0.6

_MISSING = {"", "not_available", "n/a", "na", "none", "null", "unknown", "not available"}


def is_missing(text) -> bool:
    if text is None:
        return True
    t = str(text).strip().lower()
    return t in _MISSING or t.startswith("not_available")


def combine_dimensions(
    sims: dict[str, float | None],
    *,
    errors: dict[str, str] | None = None,
    weights: dict[str, float] = WEIGHTS,
    threshold: float = PROCEED_THRESHOLD,
    min_coverage: float = MIN_COVERAGE,
) -> dict:
    errors = errors or {}
    breakdown: dict[str, dict] = {}
    weighted_sum = 0.0
    coverage = 0.0
    insufficient: list[str] = []
    failed: list[str] = []
    for dim, w in weights.items():
        sim = sims.get(dim)
        if sim is None:
            status = FAILED if dim in errors else INSUFFICIENT
            (failed if status == FAILED else insufficient).append(dim)
            entry = {
                "status": status,
                "cosine_similarity": None,
                "weight": w,
                "weighted_score": None,
            }
            if dim in errors:
                entry["error"] = errors[dim]
            breakdown[dim] = entry
            continue
        sim = float(sim)
        weighted_sum += sim * w
        coverage += w
        breakdown[dim] = {
            "status": SCORED,
            "cosine_similarity": round(sim, 4),
            "weight": w,
            "weighted_score": round(sim * w, 4),
        }
    score = round(weighted_sum / coverage, 3) if coverage > 0 else None
    missing_required = any(breakdown[d]["status"] != SCORED for d in REQUIRED_DIMENSIONS)
    status = INSUFFICIENT if (missing_required or coverage < min_coverage) else SCORED
    proceed = bool(status == SCORED and score is not None and score >= threshold)
    if status == INSUFFICIENT:
        note = "Insufficient evidence — not enough scored dimensions to decide"
    else:
        note = "Proceed" if proceed else "Do not proceed"
    return {
        "score": score,
        "proceed": proceed,
        "status": status,
        "coverage": round(coverage, 3),
        "insufficient_dimensions": insufficient,
        "failed_dimensions": failed,
        "reasoning_breakdown": breakdown,
        "decision_note": note,
    }
