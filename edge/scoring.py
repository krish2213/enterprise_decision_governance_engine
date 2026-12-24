"""Deterministic combination of per-dimension results into one compatibility score.

A dimension with no usable evidence is `insufficient_evidence`; it is excluded from
the weighted mean (never replaced by a placeholder value). The overall result is
`insufficient_evidence` when the demand-fit dimension is missing or when the
evidenced weight (coverage) is below MIN_COVERAGE; it then has no `score`, only a
`partial_score` (the mean over the evidenced dimensions), never a verdict.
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
    reasons: dict[str, str] | None = None,
    weights: dict[str, float] = WEIGHTS,
    threshold: float = PROCEED_THRESHOLD,
    min_coverage: float = MIN_COVERAGE,
) -> dict:
    errors = errors or {}
    reasons = reasons or {}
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
            if dim in reasons:
                entry["reason"] = reasons[dim]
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
    mean = round(weighted_sum / coverage, 3) if coverage > 0 else None
    missing_required = any(breakdown[d]["status"] != SCORED for d in REQUIRED_DIMENSIONS)
    status = INSUFFICIENT if (missing_required or coverage < min_coverage) else SCORED
    # An insufficient result has no headline score: the mean over a few dimensions
    # would read like a verdict. It is kept as partial_score, with its coverage.
    score = mean if status == SCORED else None
    proceed = bool(status == SCORED and score is not None and score >= threshold)
    if status == INSUFFICIENT:
        note = "Insufficient evidence — not enough scored dimensions to decide"
    else:
        note = "Proceed" if proceed else "Do not proceed"
    return {
        "score": score,
        "partial_score": None if status == SCORED else mean,
        "scored_dimensions": sum(1 for b in breakdown.values() if b["status"] == SCORED),
        "total_dimensions": len(weights),
        "proceed": proceed,
        "status": status,
        "coverage": round(coverage, 3),
        "insufficient_dimensions": insufficient,
        "failed_dimensions": failed,
        "reasoning_breakdown": breakdown,
        "decision_note": note,
    }


# ── v2 scoring from typed contexts ────────────────────────────────────────────
DEMAND_SOURCES = ("principal_problem_domain", "principal_company_services")

# Sides whose data each dimension's rule uses; each needs >= 1 verified claim.
EVIDENCE_SIDES: dict[str, tuple[str, ...]] = {
    "target_priority_demands": ("principal", "client"),
    "target_size_fit": ("principal", "client"),
    "target_financial_stability": ("client",),
    "target_regulatory_constraints": ("principal", "client"),
    "target_risk_profile": ("principal", "client"),
    "target_long_term_potential": ("client",),
}
METHOD = {d: "rule" for d in WEIGHTS} | {"target_priority_demands": "embedding"}


def _cosine(a, b) -> float:
    import math

    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        raise ValueError("zero-length embedding")
    return dot / (na * nb)


def typed_profiles(company: dict, client: dict):
    """The validated typed profiles the rule-based dimensions use (principal, client)."""
    from edge.profiles import ClientProfile, PrincipalProfile

    return (
        PrincipalProfile.model_validate((company or {}).get("profile") or {}),
        ClientProfile.model_validate((client or {}).get("profile") or {}),
    )


def score_contexts(company: dict, client: dict, sources: dict[str, str], embedder=None) -> dict:
    """Deterministic score from CompanyContext/ClientContext dicts.

    Demand fit uses embeddings (the only embedding-based dimension); all other
    dimensions use typed fields and rules. Claims are verified against `sources`;
    a dimension lacking a verified claim for a side it uses is insufficient_evidence.
    """
    from edge import rules
    from edge.evidence import Claim, verify_claims

    company, client = company or {}, client or {}
    claims = [Claim.model_validate(c) for c in (company.get("claims") or [])]
    claims += [Claim.model_validate(c) for c in (client.get("claims") or [])]
    verification = verify_claims(claims, sources or {}, dimensions=set(WEIGHTS))

    principal, prospect = typed_profiles(company, client)

    sims: dict[str, float | None] = {}
    errors: dict[str, str] = {}
    reasons: dict[str, str] = {}
    for dim in WEIGHTS:
        missing_sides = [s for s in EVIDENCE_SIDES[dim] if not verification.has_verified(dim, s)]
        if missing_sides:
            sims[dim] = None
            reasons[dim] = "no verified claim for: " + ", ".join(missing_sides)

    def rule(dim, value, why):
        if dim in reasons:
            return
        sims[dim] = value
        if value is None:
            reasons[dim] = why

    rule(
        "target_size_fit",
        rules.size_fit(principal.minimum_client_scale, prospect.scale),
        "no scale figure known on both sides",
    )
    rule(
        "target_financial_stability",
        rules.financial_fit(prospect.financial_health),
        "client financial health unknown",
    )
    rule(
        "target_regulatory_constraints",
        rules.regulatory_fit(principal.regulatory_frameworks, prospect.regulatory_frameworks),
        "regulatory frameworks unknown on one side",
    )
    rule(
        "target_risk_profile",
        rules.risk_fit(prospect.risk_level, principal.risk_tolerance),
        "risk level or tolerance unknown",
    )
    rule(
        "target_long_term_potential",
        rules.long_term_fit(prospect.growth_outlook),
        "client growth outlook unknown",
    )

    dim = "target_priority_demands"
    if dim not in reasons:
        source_text = ". ".join(
            str(company.get(k)) for k in DEMAND_SOURCES if not is_missing(company.get(k))
        )
        target_text = client.get("target_priority_demands")
        if not source_text or is_missing(target_text):
            sims[dim] = None
            reasons[dim] = "demand or service description missing"
        else:
            try:
                if embedder is None:
                    from edge.embeddings import get_embedder

                    embedder = get_embedder()
                # one request for both texts (same task type, so comparable)
                a, b = embedder.embed_documents([source_text, str(target_text)])
                sims[dim] = _cosine(a, b)
            except Exception as e:  # surfaced as a failed dimension, and logged by caller
                sims[dim] = None
                errors[dim] = f"{type(e).__name__}: {e}"

    result = combine_dimensions(sims, errors=errors, reasons=reasons)
    for d, entry in result["reasoning_breakdown"].items():
        entry["method"] = METHOD[d]
    result["evidence"] = verification.summary()
    return result


def reconcile(agent_output: dict | None, recomputed: dict, tolerance: float = 1e-3):
    """Compare the Scorer agent's output with the Python recompute. The recompute
    always wins; returns (final, mismatch_or_None)."""
    if not agent_output:
        return recomputed, {
            "fields": ["missing"],
            "agent_score": None,
            "recomputed_score": recomputed.get("score"),
        }
    fields = []
    a, r = agent_output.get("score"), recomputed.get("score")
    if (a is None) != (r is None) or (a is not None and abs(float(a) - float(r)) > tolerance):
        fields.append("score")
    for key in ("status", "proceed"):
        if agent_output.get(key) != recomputed.get(key):
            fields.append(key)
    if not fields:
        return recomputed, None
    return recomputed, {
        "fields": fields,
        "agent_score": a,
        "recomputed_score": r,
        "agent_status": agent_output.get("status"),
        "recomputed_status": recomputed.get("status"),
    }
