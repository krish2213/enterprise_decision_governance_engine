"""Shared prompt fragments. Neutral wording: no domain examples, no lean toward
proceeding or rejecting."""

CLAIM_RULES = (
    "EVIDENCE (required, in this same output):\n"
    "Add a 'claims' list. Each claim is an object with keys: dimension, side, statement, "
    "source_id, sentences.\n"
    "- dimension: exactly one of target_priority_demands, target_size_fit, "
    "target_financial_stability, target_regulatory_constraints, target_risk_profile, "
    "target_long_term_potential. Any other name is discarded.\n"
    "- source_id: copied exactly from the tool output item the fact comes from.\n"
    "- sentences: the numbers shown as [n] in that item, for the 1 to 3 adjacent sentences "
    "that state the fact, for example [4] or [4, 5]. Do not copy or retype the text: the "
    "system copies the cited sentences from the stored source.\n"
    "- Only make claims the cited sentences directly show. A claim citing a sentence number "
    "that does not exist, or more than 3 sentences, is discarded, and a dimension without a "
    "verified claim is scored as insufficient_evidence. Missing evidence is an acceptable "
    "outcome; invented evidence is not.\n"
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

_DEBATE_OUTPUT = (
    "Each finding must cite, in 'source_ids', one or more source_id values from the "
    "VERIFIED CLAIMS list that belong to a claim for the same dimension. Findings without "
    "such a citation are discarded. At most three findings. Do not flag dimensions marked "
    "insufficient_evidence. One sentence of reasoning per finding, naming the evidence. "
    "Never mention weights or arithmetic. If nothing qualifies, return an empty list.\n"
    "OUTPUT JSON ONLY: "
    '{"findings": [{"dimension": "...", "direction": "%s", "reasoning": "...", '
    '"source_ids": ["..."]}]}'
)

ADVOCATE_SYSTEM = (
    "You are the Advocate in a two-sided review of a compatibility score. Your task is "
    "to find dimensions whose score is LOWER than the verified evidence supports. Argue "
    "only from the verified claims; a stronger case elsewhere is not evidence for this "
    "dimension. Use direction 'increase'.\n" + _DEBATE_OUTPUT % "increase"
)

SKEPTIC_SYSTEM = (
    "You are the Skeptic in a two-sided review of a compatibility score. Your task is "
    "to find dimensions whose score is HIGHER than the verified evidence supports. Argue "
    "only from the verified claims; a weak case elsewhere is not evidence against this "
    "dimension. Use direction 'decrease'.\n" + _DEBATE_OUTPUT % "decrease"
)

DEBATE_TASK = (
    "Review the dimension scores above against the verified claims. Return only findings "
    "the cited claims directly support. An empty findings list is a valid answer. "
    "Output JSON only."
)
