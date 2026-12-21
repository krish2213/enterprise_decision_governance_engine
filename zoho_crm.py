"""CRM push used by the pipeline. Delegates to edge.crm (mock by default)."""

from edge.crm import Lead, get_crm_adapter
from error_handler import log_error


def _build_description(report, org_name: str, score, classification: str) -> str:
    dims = ", ".join(getattr(report, "reviewed_dimensions", None) or []) or "none"
    score_txt = f"{score:.2f}" if score is not None else "insufficient evidence"
    return (
        f"EDGE compatibility score: {score_txt}\n"
        f"Verdict: {classification}\n"
        f"Reviewed dimensions: {dims}\n\n"
        f"Suitability: {getattr(report, 'suitability_statement', '') or 'not available'}\n\n"
        f"Positioning: {getattr(report, 'positioning_note', '') or 'not available'}"
    )


def push_lead_to_zoho(org_name: str, report, score, classification: str, run_id: str = "") -> dict:
    """Push one lead through the configured CRM adapter. Never raises; a failure is
    returned as {"status": "failed", "error": ...} and logged."""
    try:
        adapter = get_crm_adapter()
        lead = Lead(
            org_name=org_name,
            run_id=run_id,
            score=score,
            classification=classification,
            description=_build_description(report, org_name, score, classification),
        )
        return adapter.push_lead(lead)
    except Exception as e:
        log_error("crm", "push_lead_to_zoho", e, {"org_name": org_name, "run_id": run_id})
        return {"status": "failed", "org_name": org_name, "error": f"{type(e).__name__}: {e}"}
