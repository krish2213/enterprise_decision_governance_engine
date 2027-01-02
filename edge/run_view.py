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
    "stopped": PERSON,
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


def _month(date: str | None) -> str | None:
    """ "2027-03-15" or "2027-03" -> "March 2027"; anything else as stored."""
    from datetime import datetime

    if not date:
        return None
    try:
        return datetime.strptime(str(date)[:7], "%Y-%m").strftime("%B %Y")
    except ValueError:
        return str(date)


def _link(item: dict | None, links: list[dict] | None) -> tuple[str | None, str | None]:
    """(source_id, url) behind a matrix item: its own url (a page the Researcher read),
    else the one link known for its source; None when there is none or several."""
    if not item:
        return None, None
    sid = item.get("source_id")
    if item.get("url"):
        return sid, item["url"]
    found = next((x.get("links") or [] for x in links or [] if x.get("source_id") == sid), [])
    return sid, found[0]["url"] if len(found) == 1 else None


def _signal(matrix: dict, item: str) -> dict | None:
    signals = ((matrix or {}).get("timing") or {}).get("signals") or []
    if item.startswith("timing:") and item[7:].isdigit() and int(item[7:]) < len(signals):
        return signals[int(item[7:])]
    return None


def _blockers(outcome: dict, matrix: dict) -> list[dict]:
    """What the fired rule rests on, from the stored outcome: the deciding blocker(s)
    first, in the order the rule checks them, then other unresolved items that would
    also stop a better outcome. Empty for Pursue."""
    from edge.outcome import subject

    rule = outcome.get("rule")
    if rule is None or rule == 6:
        return []
    checks = outcome.get("deal_breakers") or {}
    reqs = outcome.get("requirements") or []
    gaps = outcome.get("gaps") or []
    disputed = set(outcome.get("disputed") or [])

    def entry(item, kind, text, status=None):
        return {"claim_id": None, "claim_ids": [], "item": item, "kind": kind,
                "text": _cut(text), "why": None, "status": status, "basis": "rule",
                "rule": rule, "deciding": False}  # fmt: skip

    def check(name, c):
        about = subject(matrix, name)
        return entry(name, "deal_breaker", f"Deal-breaker check {name} is {c.get('status')}"
                     + (f" ({about})." if about else "."), c.get("status"))  # fmt: skip

    def req(r):
        how = "not met, no stated plan" if r.get("gating") == "deal_breaker" else r.get("status")
        return entry(r.get("id"), "requirement", f"Mandatory supplier requirement "
                     f"{r.get('id')} is {how}: {r.get('statement')}", r.get("status"))  # fmt: skip

    proven = [check(k, c) for k, c in checks.items() if c.get("status") == "proven"]
    blocking = [req(r) for r in reqs if r.get("gating") == "deal_breaker"]
    open_checks = [
        check(k, c) for k, c in checks.items() if c.get("status") in ("unknown", "disputed")
    ]
    open_reqs = [req(r) for r in reqs if r.get("gating") == "open"]
    unconfirmed = [
        entry(g.get("id"), "unconfirmed", g.get("text") or "")
        for g in gaps
        if g.get("kind") == "unconfirmed"
    ]
    no_direct = []
    needs = [n for n in (matrix or {}).get("needs") or [] if not n.get("unconfirmed")]
    if rule == 4 and not any(
        (n.get("match") or {}).get("label") == "Direct"
        and n.get("kind") == "stated_priority"
        and n.get("id") not in disputed
        for n in needs
    ):
        no_direct = [entry(None, "need_match", "No stated priority has a Direct match.")]
    if rule == 1:
        deciding = proven + blocking
    elif rule in (2, 3, 5) and not (rule == 5 and unconfirmed):
        deciding = [entry(None, "rule", outcome.get("reason") or "")]
    elif rule == 5:
        deciding = unconfirmed
    else:  # rule 4, in the order _decide names its reason
        deciding = open_checks or open_reqs or no_direct or unconfirmed
    for d in deciding:
        d["deciding"] = True
    rest = [b for b in proven + blocking + open_checks + open_reqs + no_direct + unconfirmed
            if b not in deciding]  # fmt: skip
    return deciding + rest


def reasons(
    cc: dict | None,
    matrix: dict | None,
    outcome: dict | None,
    links: list[dict] | None = None,
) -> dict:
    """Reasons to go ahead and to hold back, built by code from stored data (owner,
    2026-12-27).

    hold_back: first what decided the outcome, from the fired rule's own stored blockers
    (the deciding one first, `deciding: true`), then other unresolved blockers, then
    claims the cross-check rejected; one entry per item, the claims about it merged
    into `claim_ids`.
    go_ahead: claims the cross-check confirmed that argue for going ahead: matches,
    timing signals (their stored text, month and source), needs the seller covers (with
    their source link) and checks or seller credentials that came out well.
    left_out: every other confirmed claim, with why. So each confirmed claim appears
    once, in one of the three lists. Unchecked claims and review challenges are not
    reasons."""
    m, o = matrix or {}, outcome or {}
    hold = _blockers(o, m) if outcome else []
    if not cc or not cc.get("verdicts"):
        why = "The run has no cross-check record." if not cc else (
            "No claim was judged by the cross-check.")  # fmt: skip
        return {"go_ahead": None, "hold_back": hold if outcome else None, "left_out": None,
                "reason": why}  # fmt: skip
    verdicts = {v["id"]: v for v in cc.get("verdicts") or []}
    needs = {n.get("id"): n for n in m.get("needs") or []}
    reqs = {r.get("id"): r for r in m.get("requirements") or []}
    checks = o.get("deal_breakers") or {}
    dropped = {d.get("item"): d for d in cc.get("dropped_items") or []}
    by_item = {h["item"]: h for h in hold if h["item"]}
    go, left = [], []

    def same_reason(c) -> dict | None:
        """A rule entry that already says what this rejected claim says: no stated priority
        is matched (a rejected match), or no current timing (a rejected signal)."""
        about = {"match": "need_match", "timing": "rule"}.get(c.get("kind"))
        return next(
            (h for h in hold if h["kind"] == about and h["item"] is None and h["rule"] in (4, 5)),
            None,
        )

    def to_hold(c, text, why=None):
        h = by_item.get(c.get("item")) or same_reason(c)
        if h is None:
            h = {"claim_id": c["id"], "claim_ids": [], "item": c.get("item"),
                 "kind": c.get("kind"), "text": _cut(text), "why": None, "status": None,
                 "basis": "cross_check", "rule": None, "deciding": False}  # fmt: skip
            hold.append(h)
            by_item[c.get("item")] = h
        h["claim_ids"].append(c["id"])
        if h["claim_id"] is None:
            h["claim_id"] = c["id"]
        if why and not h["why"]:
            h["why"] = _cut(why, 200)

    for c in cc.get("claims") or []:
        v = verdicts.get(c.get("id"))
        kind, item = c.get("kind"), c.get("item")
        if v is None or kind == "challenge":
            continue
        base = {"claim_id": c["id"], "item": item, "kind": kind}
        if item in dropped:
            if v.get("supported"):
                left.append(base | {"text": _cut(f"Confirmed: {c.get('claim')}"),
                                    "why": "The item was dropped: "
                                    + str(dropped[item].get("reason") or "its claim was rejected")})  # fmt: skip
            continue
        if not v.get("supported"):
            to_hold(c, f"Not supported: {c.get('claim')}", v.get("reason"))
            continue
        need = needs.get(item)
        if kind == "match":
            sid, url = _link(need, links)
            go.append(base | {"text": _cut(f"Confirmed: {c.get('claim')}"), "source_id": sid,
                              "url": url})  # fmt: skip
        elif kind == "timing":
            s = _signal(m, item) or {}
            sid, url = _link(s, links)
            month = _month(s.get("date"))
            go.append(base | {"text": _cut(f"{s.get('statement') or c.get('claim')}"
                                           f" ({month or 'no date'}, source {sid or 'unknown'})"),
                              "statement": s.get("statement"), "month": month,
                              "date": s.get("date"), "source_id": sid, "url": url})  # fmt: skip
        elif kind == "need":
            sid, url = _link(need, links)
            label = ((need or {}).get("match") or {}).get("label")
            kind_text = (
                "stated priority" if (need or {}).get("kind") == "stated_priority" else "need"
            )
            by = ", found by the Researcher" if (need or {}).get("found_by") == "researcher" else ""
            text = _cut(f"Confirmed client {kind_text}{by}: {(need or {}).get('statement')}")
            extra = {"source_id": sid, "url": url}
            # A real need stays a reason to go ahead when only its match was rejected.
            if label in ("Direct", "Partial"):
                go.append(base | extra | {"text": text})
            else:
                left.append(base | extra | {"text": text, "why": f"The need is real, but the "
                            f"seller's services do not cover it (labelled {label})."})  # fmt: skip
        elif kind == "deal_breaker":
            if (checks.get(item) or {}).get("status") == "proven":
                to_hold(c, f"Confirmed: {c.get('claim')}")
            else:
                go.append(base | {"text": _cut(f"Confirmed: {c.get('claim')}")})
        elif kind == "requirement" and c["id"].endswith(":seller"):
            if (reqs.get(item) or {}).get("status") == "met":
                go.append(base | {"text": _cut(f"Confirmed: {c.get('claim')}")})
            else:
                to_hold(c, f"Confirmed: {c.get('claim')}")
        elif kind == "requirement":
            if item in by_item:  # the client really has the requirement that holds it back
                to_hold(c, f"Confirmed: {c.get('claim')}")
            else:
                r = reqs.get(item) or {}
                why = ("The seller meets it (see the seller's claim)." if r.get("status") == "met"
                       else f"A {r.get('level') or 'non-mandatory'} requirement; it does not "
                       "gate the outcome.")  # fmt: skip
                left.append(base | {"text": _cut(f"Confirmed: {c.get('claim')}"), "why": why})
        else:
            left.append(base | {"text": _cut(f"Confirmed: {c.get('claim')}"),
                                "why": f"Claim kind {kind!r} is not a reason either way."})  # fmt: skip
    size = checks.get("size") or {}
    told = {x["claim_id"] for x in go} | {i for h in hold for i in h["claim_ids"]}
    if size.get("status") == "clear" and size.get("figure") and "size" not in told | dropped.keys():
        go.append(_size_reason(size))  # code compared a quoted headcount; no verdict needed
    return {"go_ahead": go, "hold_back": _once(hold), "left_out": left, "reason": None}


def _size_reason(size: dict) -> dict:
    return {"claim_id": "size", "item": "size", "kind": "deal_breaker",
            "text": f"Quoted headcount: about {size['figure']:,} employees, above the minimum "
            f"of {size.get('minimum') or 0:,}."}  # fmt: skip


def _once(hold: list[dict]) -> list[dict]:
    """Reasons to hold back with the same words, as one."""
    out: dict[str, dict] = {}
    for h in hold:
        key = h["text"].casefold()
        first = out.setdefault(key, h)
        if first is not h:
            first["claim_ids"] += [i for i in h["claim_ids"] if i not in first["claim_ids"]]
            first["why"] = first["why"] or h["why"]
    return list(out.values())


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


# ── the outcome in the runs list (owner, 2026-12-27) ──


def outcome_row(
    outcome: dict | None, matrix: dict | None, cc: dict | None, lines: dict | None = None
) -> dict:
    """The stored outcome's short reason (written by code when the rules ran), the written
    "why" of newer analyses (`lines`, edge/writers.py), and how many open items it leaves,
    counted as on the run page. All null for a run without a
    stored outcome (failed early, or made before decision 0012)."""
    from edge.outreach import client_rejected_requirements, open_items

    if not outcome or not outcome.get("outcome"):
        return {"outcome_reason": None, "why": None, "open_items": None}
    items = open_items(outcome, matrix, client_rejected_requirements(matrix, cc))
    lines = lines or {}
    written = (lines.get("parts") or {}).get("headline") or {}
    why = written.get("why") if lines.get("outcome") == outcome["outcome"] else None
    return {"outcome_reason": outcome.get("reason"), "why": why, "open_items": len(items)}
