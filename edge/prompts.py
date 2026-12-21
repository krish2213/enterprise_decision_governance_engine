"""Shared prompt fragments. Neutral wording: no domain examples, no lean toward
proceeding or rejecting."""

CLAIM_RULES = (
    "EVIDENCE (required, in this same output):\n"
    "Add a 'claims' list. Each claim is an object with keys: dimension, side, statement, "
    "source_id, quote.\n"
    "- dimension: one of target_priority_demands, target_size_fit, "
    "target_financial_stability, target_regulatory_constraints, target_risk_profile, "
    "target_long_term_potential.\n"
    "- source_id: copied exactly from the tool output item the quote comes from.\n"
    "- quote: words copied exactly from that item's text (a short span, not a paraphrase).\n"
    "- Only make claims a quote directly shows. A claim whose quote is not found in its "
    "source is discarded, and a dimension without a verified claim is scored as "
    "insufficient_evidence. Missing evidence is an acceptable outcome; invented evidence is not.\n"
)

PRINCIPAL_PROFILE_RULES = (
    "TYPED PROFILE (required key 'profile'):\n"
    "  minimum_client_scale: {employees, annual_revenue_usd, locations} — the smallest "
    "client the principal serves; numbers only, null when not stated.\n"
    "  risk_tolerance: one of low | moderate | high | unknown.\n"
    "  regulatory_frameworks: list of framework or regulation names the principal covers "
    "(empty if not stated).\n"
    "Use side='principal' for claims about the principal.\n"
)

CLIENT_PROFILE_RULES = (
    "TYPED PROFILE (required key 'profile'):\n"
    "  scale: {employees, annual_revenue_usd, locations} — numbers only, null when not stated.\n"
    "  financial_health: one of strong | stable | stressed | distressed | unknown.\n"
    "  risk_level: one of low | moderate | high | unknown.\n"
    "  regulatory_frameworks: list of framework or regulation names the client must meet "
    "(empty if not stated).\n"
    "  growth_outlook: one of expanding | stable | contracting | unknown.\n"
    "Use side='client' for claims about the client.\n"
)

REVIEWER_TASK = (
    "Check whether any dimension's score is inconsistent with the evidence above, in "
    "either direction. Do not assume the client is a good or a bad fit. If every "
    "dimension is consistent with the evidence, return an empty findings list. "
    "Output JSON only."
)
