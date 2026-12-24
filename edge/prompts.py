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
    "- sentences: the numbers shown as [n] in that item, for the 1 to 3 sentences that "
    "state the fact, for example [4] or [4, 9]. Do not copy or retype the text: the "
    "system copies the cited sentences from the stored source.\n"
    "- Only make claims the cited sentences directly show. A claim citing a sentence number "
    "that does not exist, or more than 3 sentences, is discarded, and a dimension without a "
    "verified claim is scored as insufficient_evidence. Missing evidence is an acceptable "
    "outcome; invented evidence is not.\n"
)

_CITE = (
    "Each item cites 'source_id' (copied exactly from the tool output item, including the "
    "part after the colon) and 'sentences' "
    "(the [n] numbers of the 1 to 3 sentences that state it). Do not copy the text; the "
    "system copies it, and drops any item whose citation does not check out.\n"
)

SERVICE_RULES = (
    "SERVICES AND LIMITS (required keys 'services' and 'limits', from the principal's "
    "documents only):\n"
    "  services: one object per concrete service, product or delivery capacity the principal "
    "offers, with keys id (S1, S2, ...), statement, source_id, sentences. A stated capacity "
    "(for example 'supports over 4,000 locations' or '24/7 support in 40 countries') is its "
    "own service, with the number as stated, so a client's capacity requirement can be "
    "matched against it.\n"
    "  limits: only what the documents state outright, with keys kind, value, source_id, "
    "sentences. kind 'min_employees' (value: the smallest client headcount served, digits "
    "only) or 'unsupported_regulation' (value: a regulation the principal says it cannot "
    "meet). Empty list when nothing is stated; defaults then apply.\n" + _CITE
)

NEED_RULES = (
    "NEEDS, FACTS AND TIMING (required keys 'needs', 'facts', 'timing_signals', from "
    "client sources only: uploaded documents, web profile, news):\n"
    "  needs: one object per distinct client need (never several needs in one statement: "
    "a sentence listing three priorities gives three needs citing the same sentence), with "
    "keys id (N1, N2, ...), statement, "
    "kind, source_id, sentences. kind is 'stated_priority' when the source presents it as a "
    "priority, goal or requirement, otherwise 'passing_mention'. A capacity the client "
    "requires of a partner (scale, coverage, hours, certifications) is a need too.\n"
    "  facts: only these kinds, each with keys kind, value, date (YYYY-MM-DD or YYYY-MM, or "
    "null), source_id, sentences: 'employees' (a stated headcount), 'regulation' (a "
    "regulation the client must meet), 'financial_distress' (only a dated bankruptcy or "
    "insolvency filing, a debt default, or a going-concern warning; layoffs or a lawsuit "
    "are not distress).\n"
    "  timing_signals: only a project, tender, expansion or leadership change that makes now "
    "a good time; sales results, traffic, promotions and long-term targets ('by 2030') are "
    "not timing signals. Keys statement, date, source_id, sentences. date is YYYY-MM-DD or "
    "YYYY-MM as written in the cited text (news items state 'published YYYY-MM-DD': copy "
    "it), or null.\n"
    "Sentences flagged (priority), (need), (size), (compliance) or (timing) are the first "
    "place to look. Empty lists are acceptable; invented items are not.\n" + _CITE
)

NEED_MATCH_RULES = (
    "NEED MATCHING (required key 'need_matches', in this same answer; no tool call):\n"
    "For every need in the ClientContext 'needs' list, add one object with keys need_id, "
    "service_id, label, reason, matching it to the best service in the CompanyContext "
    "'services' list:\n"
    "  Direct  : the service addresses the need as stated (service_id required).\n"
    "  Partial : the service addresses part of the need (service_id required).\n"
    "  None    : the principal's services were checked and nothing fits (service_id null).\n"
    "  Unknown : you cannot tell from what is given (service_id null).\n"
    "When the need states a figure (locations, markets, days, headcount), Direct requires "
    "the service's stated figure to meet it; a smaller figure is Partial at most, and the "
    "reason names both figures.\n"
    "reason is one line. Use only the ids given; a match with an unknown id is discarded and "
    "the need stays Unknown.\n"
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
