"""What the UI shows about a finished run, built by code from stored data only (owner,
2026-12-27): each agent's one-line result, reasons to go ahead and to hold back, the
final result (decision, changed outcome, Zoho), the research result for the runs list,
and who each audit event comes from. No model call. Older runs that lack the data get
null, never a made-up value."""

from __future__ import annotations

from edge.crm import crm_lead

# ── audit events: who each comes from ──
PERSON, AGENT, SYSTEM, ZOHO = "person", "agent", "system", "zoho"
AUDIT_SOURCES = {
    "run_started": PERSON,
    "approved": PERSON,
    "rejected": PERSON,
    "crm_not_sent": PERSON,  # "Finished without sending", chosen by a person
    "first_outcome": SYSTEM,  # code applies the six rules
    "final_outcome": SYSTEM,
    "cross_check_summary": SYSTEM,  # a code step that asks a second model (Groq)
    "crm_skipped": SYSTEM,  # Zoho sending is off on this server
    "research_summary": AGENT,  # the Researcher
    "crm_push": ZOHO,
    "crm_login_failed": ZOHO,
}


def audit_source(event: str) -> str:
    return AUDIT_SOURCES.get(event, SYSTEM)


def with_sources(entries: list[dict]) -> list[dict]:
    return [{**e, "source": audit_source(e.get("event") or "")} for e in entries or []]


# ── each agent's one-line result ──


def _n(n: int, word: str, plural: str | None = None) -> str:
    return f"{n} {word if n == 1 else (plural or word + 's')}"


def _result_line(agent: str, art: dict, source_counts: dict | None) -> str | None:
    m = art.get("need_matrix")
    review, research = art.get("review"), art.get("research")
    report, outreach, outcome = art.get("report"), art.get("outreach"), art.get("outcome")
    if agent == "company_analyst":
        if m is None:
            return None
        return (
            f"{_n(len(m.get('services') or []), 'service')} and "
            f"{_n(len(m.get('credentials') or []), 'credential')} of the seller listed"
        )
    if agent == "client_collector":
        if not source_counts:
            return None
        news = source_counts.get("news", 0)
        web = sum(v for k, v in source_counts.items() if k.startswith("web_"))
        return f"{_n(web, 'web result')} and {_n(news, 'news item')} collected"
    if agent == "client_synthesizer":
        if m is None:
            return None
        needs = [n for n in m.get("needs") or [] if n.get("found_by") != "researcher"]
        signals = (m.get("timing") or {}).get("signals") or []
        return (
            f"{_n(len(needs), 'need')}, {_n(len(m.get('requirements') or []), 'requirement')}, "
            f"{_n(len(m.get('facts') or []), 'fact')} and {_n(len(signals), 'timing signal')} "
            "listed"
        )
    if agent == "scorer":
        if m is None:
            return None
        c = m.get("counts") or {}
        return (
            f"Needs labelled: {c.get('direct', 0)} Direct, {c.get('partial', 0)} Partial, "
            f"{c.get('none', 0)} None, {c.get('unknown', 0)} Unknown"
        )
    if agent in ("advocate", "skeptic"):
        if review is None:
            return None
        status = review.get("review_status")
        if status in ("disabled", "skipped", "failed"):
            return {"disabled": "Review turned off", "skipped": "Nothing to challenge",
                    "failed": "The review failed"}[status]  # fmt: skip
        role = agent.capitalize()
        made = [c for c in review.get("accepted") or [] if c.get("role") == role]
        lost = [c for c in review.get("rejected") or [] if c.get("role") == role]
        return f"{_n(len(made) + len(lost), 'challenge')}, {len(made)} accepted by the arbiter"
    if agent == "researcher":
        if research is None:
            return None
        status = research.get("status")
        if status != "completed":
            return f"{str(status).capitalize()}: {research.get('reason') or 'no reason recorded'}"
        u = research.get("usage") or {}
        line = (
            f"{_n(int(u.get('searches') or 0), 'search', 'searches')}, "
            f"{_n(int(u.get('page_reads') or 0), 'page')} read, "
            f"{_n(len(research.get('added') or []), 'finding')} added"
        )
        before = (research.get("outcome_before") or {}).get("outcome")
        after = (research.get("outcome_after") or {}).get("outcome")
        if before and after and before != after:
            line += f"; outcome {before} to {after}"
        return line
    if agent == "auditor":
        note = (report or {}).get("approver_note")
        if not note:
            return None
        return f"Approver note written, {_n(len(note.get('verify_first') or []), 'fact')} to check first"
    if agent == "reporter":
        return "Executive report written" if report else None
    if agent == "outreach_strategist":
        if outreach is None:
            if outcome and outcome.get("outcome") and report:
                return f"Not drafted: the outcome is {outcome['outcome']}"
            return None
        if outreach.get("status") == "not_generated":
            return "Draft rejected by the code checks; not generated"
        people = outreach.get("decision_makers") or []
        return f"Outreach drafted for {_n(len(people), 'contact')}"
    return None


def agent_results(times: list[dict], artifacts: dict, source_counts: dict | None) -> list[dict]:
    """Each agent with its times (edge.progress.agent_times) and a one-line result."""
    return [{**t, "result": _result_line(t["agent"], artifacts, source_counts)} for t in times]


# ── reasons to go ahead and to hold back ──
MAX_TEXT = 300


def _cut(text: str, n: int = MAX_TEXT) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def reasons(cc: dict | None, matrix: dict | None, outcome: dict | None) -> dict:
    """Reasons built only from claims the cross-check judged: confirmed ones for or against
    going ahead, and rejected ones against. Unchecked claims and review challenges are
    left out. Null with a reason when the run has no cross-check record."""
    if not cc:
        return {"go_ahead": None, "hold_back": None,
                "reason": "The run has no cross-check record."}  # fmt: skip
    if not cc.get("verdicts"):
        return {"go_ahead": None, "hold_back": None,
                "reason": "No claim was judged by the cross-check."}  # fmt: skip
    verdicts = {v["id"]: v for v in cc.get("verdicts") or []}
    reqs = {r.get("id"): r for r in (matrix or {}).get("requirements") or []}
    checks = (outcome or {}).get("deal_breakers") or {}
    dropped = {d.get("item") for d in cc.get("dropped_items") or []}
    go, hold = [], []
    for c in cc.get("claims") or []:
        v = verdicts.get(c.get("id"))
        kind, item = c.get("kind"), c.get("item")
        if v is None or kind == "challenge" or item in dropped:
            continue
        entry = {"claim_id": c["id"], "item": item, "kind": kind}
        if not v.get("supported"):
            hold.append(entry | {"text": _cut(f"Not supported: {c.get('claim')}"),
                                 "why": _cut(v.get("reason"), 200) or None})  # fmt: skip
            continue
        text = _cut(f"Confirmed: {c.get('claim')}")
        if kind in ("match", "timing"):
            go.append(entry | {"text": text})
        elif kind == "deal_breaker":
            proven = (checks.get(item) or {}).get("status") == "proven"
            (hold if proven else go).append(entry | {"text": text})
        elif kind == "requirement" and c["id"].endswith(":seller"):
            met = (reqs.get(item) or {}).get("status") == "met"
            (go if met else hold).append(entry | {"text": text})
    return {"go_ahead": go, "hold_back": hold, "reason": None}


# ── the final result: decision, changed outcome and Zoho together ──
CRM_RESULTS = {
    "success": ("sent", "Lead sent to Zoho CRM."),
    "failed": ("failed", "Sending to Zoho CRM failed; it can be tried again."),
    "awaiting_crm_login": ("waiting", "Approved; waiting for the Zoho sign-in."),
    "off": ("not_sent", "Not sent: Zoho sending is off on this server."),
    "skipped": ("not_sent", "Finished without sending."),
    "rejected": ("not_sent", "Rejected: nothing is sent."),
}
FINAL_STATUSES = ("completed", "rejected")


def final_result(
    run: dict,
    decision: dict | None,
    outcome: dict | None,
    override: dict | None,
    pipeline: dict | None,
    zoho: dict | None,
) -> dict:
    """One place for what was decided and what happened after."""
    original = {"outcome": outcome.get("outcome"), "rule": outcome.get("rule")} if outcome else None
    final_outcome = (override or {}).get("outcome") or (original or {}).get("outcome")
    crm = (pipeline or {}).get("crm") or {}
    result, text = CRM_RESULTS.get(crm.get("status"), (None, None))
    if decision is None:
        result, text = None, None
    return {
        "status": run["status"],
        "finished": run["status"] in FINAL_STATUSES,
        "decision": (
            {k: decision.get(k) for k in ("decision", "actor", "reason", "created_at")}
            if decision
            else None
        ),
        "outcome": {
            "original": original,
            "final": final_outcome,
            "changed": bool(override),
            "override_reason": (override or {}).get("reason"),
        }
        if original
        else None,
        "crm": {
            "result": result,
            "text": text,
            "message": crm.get("ui_message"),
            "error": crm.get("error"),
            "lead": crm_lead(zoho),
        }
        if decision
        else None,
    }


# ── research in the runs list ──


def research_row(research: dict | None) -> dict:
    """Outcome before and after research, and whether research ran, was skipped, failed,
    or found nothing new. All null for runs without a research record."""
    if not research:
        return {"research": None, "outcome_before_research": None,
                "outcome_after_research": None}  # fmt: skip
    status = research.get("status")
    before, after = research.get("outcome_before"), research.get("outcome_after")
    if status == "completed":
        found = bool(research.get("added") or research.get("disputes"))
        changed = bool(before and after and before.get("outcome") != after.get("outcome"))
        result = "changed_outcome" if changed else "found_new" if found else "found_nothing_new"
    else:
        result = status
    return {"research": result, "outcome_before_research": before,
            "outcome_after_research": after}  # fmt: skip
