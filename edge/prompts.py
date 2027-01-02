"""Shared prompt fragments. Neutral wording: no domain examples, no lean toward
proceeding or rejecting."""

_CITE = (
    "Each item cites 'source_id' (copied exactly from the tool output item, including the "
    "part after the colon) and 'sentences' "
    "(the [n] numbers of the 1 to 3 sentences that state it). Do not copy the text; the "
    "system copies it, and drops any item whose citation does not check out.\n"
)

SERVICE_RULES = (
    "SERVICES, CREDENTIALS AND LIMITS (required keys 'services', 'credentials' and 'limits', "
    "from the principal's documents only):\n"
    "  services: one object per concrete service, product or delivery capacity the principal "
    "offers, with keys id (S1, S2, ...), statement, source_id, sentences. A stated capacity "
    "(for example 'supports over 4,000 locations' or '24/7 support in 40 countries') is its "
    "own service, with the number as stated, so a client's capacity requirement can be "
    "matched against it.\n"
    "  credentials: one object per condition the principal says it meets, does not meet or "
    "is working towards (a certification, licence, law, security or privacy standard, data "
    "location, insurance), with keys id (K1, K2, ...), statement (as written, keeping each "
    "standard's exact name), kind ('held', 'not_held' or 'planned'), source_id, sentences. "
    "A sentence listing several gives one credential each. Credentials are not services.\n"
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
    "requires of a partner's service (scale, coverage, delivery time) is a need too. A need is "
    "something the client wants to gain, fix, change or obtain: a priority, goal, problem, "
    "gap or requirement. What the client already is or does (its size, locations, staff, "
    "menu, opening hours, history, design) is a description, not a need: leave it out. "
    "Each need must be a current priority, plan or problem of the company, something still "
    "ahead of it. Leave out a result it has already achieved (a case study or an award about "
    "a past gain), legal or tax wording, and standard supplier or contract terms (payment, "
    "withholding, liability): none of these is a need. A sentence saying the company plans, "
    "aims or has launched a strategy to do something is a current plan: list it as a need, "
    "quote it as stated (cite that sentence), and add no need it does not mention; never "
    "infer one. A past opening or launch alone is not a plan. A source with no priority, "
    "problem or requirement gives an empty needs list.\n"
    "  requirements: one object per condition a supplier must meet to be considered: a "
    "certification, licence, law, security or privacy standard, data location, insurance "
    "or similar. A requirement is not a service and never a need. Keys id (R1, R2, ...), "
    "statement, standard (the exact name of the certification, licence, law or standard as "
    "the cited text writes it, or null when none is named), level ('mandatory' when the "
    "text says must, required or only; 'preferred' when it says preferred, ideally or a "
    "plus), scope ('all' when it applies to the whole deal; 'part' when only to some "
    "markets, products or sites), source_id, sentences. One requirement per standard.\n"
    "  Split mixed sentences: 'We seek a certified supplier of X for our new plant opening in "
    "May 2027' gives a need (X), a requirement (the certification) and a timing signal (the "
    "opening), each citing the same sentence.\n"
    "  facts: only these kinds, each with keys kind, value, date (YYYY-MM-DD or YYYY-MM, or "
    "null), source_id, sentences: 'employees' (a stated headcount), 'regulation' (a "
    "regulation the client must meet), 'financial_distress' (only a dated bankruptcy or "
    "insolvency filing, a debt default, or a going-concern warning; layoffs or a lawsuit "
    "are not distress).\n"
    "  timing_signals: only a project, tender, expansion, investment, leadership change, "
    "system change or supplier change that makes now a good time; sales results, traffic, "
    "promotions, menu items and long-term targets ('by 2030') are not timing signals. Keys statement, date, source_id, sentences. date is YYYY-MM-DD or "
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
    "REQUIREMENT CHECKS (required key 'requirement_checks'): for every item in the "
    "ClientContext 'requirements' list, one object with keys requirement_id, status, "
    "credential_id, reason, checked against the CompanyContext 'credentials' list only:\n"
    "  Met     : a 'held' credential names the same standard (credential_id required); "
    "'Halal' meets 'Halal certification'. When a requirement names several standards "
    "('FDA/USDA'), each must be held.\n"
    "  Not met : a 'not_held' or 'planned' credential shows the principal does not meet it "
    "yet (credential_id required).\n"
    "  Unknown : no credential addresses it. Silence is Unknown, never Not met.\n"
    "Never treat one standard as equal to another: a different standard, version or "
    "jurisdiction is not Met, even if similar. Services never satisfy a requirement.\n"
)

_REVIEW_OUTPUT = (
    "Each challenge names one 'item' from ITEMS YOU MAY CHALLENGE, a one-sentence 'reason', "
    "and the opposing evidence as 'source_id' and 'sentences' (the [n] numbers of 1 to 3 "
    "sentences in that source). The system copies the cited text; a challenge whose citation "
    "does not check out, or whose item is not in your list, is discarded. At most three "
    "challenges, one per item. An empty list is a valid answer.\n"
    "OUTPUT JSON ONLY: "
    '{"challenges": [{"item": "...", "reason": "...", "source_id": "...", "sentences": [1]}]}'
)

ADVOCATE_SYSTEM = (
    "You are the Advocate in the review of a lead-qualification finding. Find items that "
    "count against the lead although a source sentence contradicts them: a need labelled "
    "None, Partial or Unknown that a principal sentence shows is served, or a deal-breaker "
    "marked proven that a sentence contradicts, or a supplier requirement found not met "
    "that a principal sentence shows is met. Argue only from sentences in the sources.\n"
    + _REVIEW_OUTPUT
)

SKEPTIC_SYSTEM = (
    "You are the Skeptic in the review of a lead-qualification finding. Find items that "
    "count for the lead although a source sentence contradicts them: a Direct or Partial "
    "label the cited service does not support (check stated figures such as locations, "
    "markets or days), a timing signal that is not a current project, tender, expansion, "
    "investment, leadership, system or supplier change (a promotion, menu item or traffic "
    "news is not one), or a deal-breaker check marked clear or not found that a sentence "
    "shows may apply, or a supplier requirement found met although the principal's "
    "sentence names a different standard, version or scope. Argue only from sentences in "
    "the sources.\n" + _REVIEW_OUTPUT
)

REVIEW_TASK = (
    "Review the findings above against the sources. Challenge only what a cited sentence "
    "directly contradicts: each reason must say why the finding is wrong. If the sentences "
    "agree with a finding, do not challenge it; an empty challenge list is a good answer "
    "when nothing is wrong. Output JSON only."
)

# Every agent with a typed reply adds one (decision 0021): background for the writers.
CONTEXT_NOTE_RULE = (
    "context_note: 1 to 2 clean sentences on what you found and why it matters for this "
    "prospect. Plain words, no ids.\n"
)
