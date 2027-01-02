"""The Zoho lead's Description, written for a salesperson (owner, 2026-12-29).

Short labelled lines from stored facts only: the outcome (and any changed outcome with
its reason), why, what is proven, what is still open, the questions to ask first, who
approved it and the honest cross-check status, then the run id. Ids and codes the rules
use (N1, R1, timing:0, rule numbers, label counts) are replaced by the stored statements
and the company names. No model call. Empty lines are left out, and the text stays under
Zoho's Description limit. The preview and the push both build it here, from the same
stored data, so they are identical.
"""

from __future__ import annotations

import re
from datetime import datetime

# Zoho CRM's standard Description is a multi-line field. Its documented size was not
# checked against the live account (no web access this session; docs/BLOCKERS.md), so the
# text is kept under 2,000 characters, the smallest multi-line limit Zoho uses.
DESCRIPTION_LIMIT = 2000
MAX_ITEMS = 4  # per list
MAX_ITEM_CHARS = 200
MAX_QUESTIONS = 3

CHECKS = {"size": "company size", "regulation": "regulations", "distress": "financial distress"}
STATUS = {
    "not_found": "no proof found",
    "not_applicable": "does not apply",
    "not_met": "not met",
    "unknown": "not proven yet",
    "disputed": "disputed",
}
CHECK_STATUS = {
    "Cross-checked": "Cross-checked: a second model confirmed the claims listed as proven.",
    "Partly cross-checked": "Partly cross-checked: a second model did not judge every claim; "
    "claims it did not judge are not counted as proven.",
    "Not cross-checked": "Not cross-checked: no second model judged the claims, so nothing "
    "below counts as proven.",
}


def _cut(text: str, n: int = MAX_ITEM_CHARS) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _service(text: str) -> str:
    """A service statement without its final full stop, to join as "<service> for: …"."""
    return " ".join(str(text or "").split()).rstrip(" .")


def _lookup(matrix: dict, outcome: dict, item_id: str | None) -> str | None:
    """The stored statement behind an id (need, requirement, service or timing signal)."""
    if not item_id:
        return None
    base = re.sub(r":(match|seller)$", "", str(item_id))
    m = matrix or {}
    if re.fullmatch(r"timing:\d+", base):
        signals = (m.get("timing") or {}).get("signals") or []
        i = int(base[7:])
        return (signals[i].get("statement") if i < len(signals) else None) or None
    rows = (
        (m.get("needs") or [])
        + (m.get("requirements") or [])
        + ((outcome or {}).get("requirements") or [])
        + (m.get("services") or [])
    )
    return next((r.get("statement") for r in rows if r.get("id") == base), None)


def possessive(name: str) -> str:
    """ "Jollibee\u2019s", "FlameX Foods\u2019"."""
    return f"{name}\u2019" + ("" if name.rstrip()[-1:].casefold() == "s" else "s")


def plain(text: str, org: str, principal: str, matrix=None, outcome=None, model=False) -> str:
    """Stored text with ids swapped for their statements and roles for the names. In
    text a model wrote (`model`), only ids the run knows are swapped."""
    generic = {"N": "a need", "R": "a supplier requirement", "S": "a service"}

    def swap(m):
        st = _lookup(matrix, outcome, m.group(1))
        if st:
            return f"“{_service(st)}”"
        if model:
            return m.group(0)
        return "a timing signal" if m.group(1).startswith("timing") else generic[m.group(1)[0]]

    t = re.sub(r"\b(timing:\d+|[NRS]\d{1,2})(?::(?:match|seller))?\b", swap, str(text or ""))
    t = re.sub(r",\s*the client,", "", t, flags=re.I)
    for role, name in (("the principal", principal), ("the seller", principal),
                       ("the client", org)):  # fmt: skip
        t = re.sub(rf"\b{role}\b", lambda _m, n=name: n, t, flags=re.I)
    t = re.sub(r"\bthe cross-check\b", "the second model", t, flags=re.I)
    for code, words in STATUS.items():
        t = re.sub(rf"\b{code}\b", words, t)
    return t.replace("stated_priority", "stated priority")


def reason_words(outcome: dict, org: str, principal: str, matrix=None) -> str:
    """The fired rule's stored reason (edge/outcome.py _decide) in plain words."""
    r = str((outcome or {}).get("reason") or "")
    m = re.fullmatch(r"Proven: (.*)", r)
    if m:
        out = []
        for p in re.split(r", (?=size\b|regulation\b|distress\b|supplier requirement )", m[1]):
            q = re.fullmatch(r"supplier requirement \S+ not met \((.*)\)", p)
            if q:
                out.append(f"{principal} does not meet the supplier requirement “{q[1]}”, "
                           "with no plan")  # fmt: skip
            else:
                out.append(f"a {CHECKS[p]} deal-breaker" if p in CHECKS else plain(p, org,
                           principal, matrix, outcome))  # fmt: skip
        return "Proven: " + "; ".join(out) + "."
    m = re.fullmatch(r"(\d+) proven client need\(s\), (\d+) proven service\(s\)\.", r)
    if m:
        return f"Too little proof: {m[1]} proven need(s) of {org}, {m[2]} proven service(s) of {principal}."
    if re.fullmatch(r"All \d+ need\(s\) are labelled None\.", r):
        return f"None of {possessive(org)} needs matches what {principal} offers."
    m = re.fullmatch(r"Deal-breaker check\(s\) open: (.*)\.", r)
    if m:
        names = [CHECKS.get(c, c) for c in m[1].split(", ")]
        return f"Deal-breaker checks not settled yet: {', '.join(names)}."
    m = re.fullmatch(r"Mandatory supplier requirement\(s\) unresolved: (.*)\.", r)
    if m:
        items = []
        for rid, st in re.findall(r"(R\d+) \((\w+)\)", m[1]):
            what = _lookup(matrix, outcome, rid)
            items.append(f"“{what}” ({STATUS.get(st, st.replace('_', ' '))})" if what else None)
        if items and all(items):
            return (
                f"A must-have supplier requirement of {org} is not settled: "
                + "; ".join(items)
                + "."
            )
        return f"A must-have supplier requirement of {org} is not settled."
    if r == "No stated priority has a Direct match.":
        return f"No stated priority of {org} is fully met by {principal}."
    if r == "No Direct stated-priority match is confirmed by the cross-check.":
        return f"A second model has not confirmed a full match on a stated priority of {org}."
    if r == "No timing signal in the window is confirmed by the cross-check.":
        return f"A second model has not confirmed a current sign that {org} is buying."
    m = re.fullmatch(r"No dated timing signal in the last (\S+) months\.", r)
    if m:
        return f"No dated sign in the last {m[1]} months that {org} is buying."
    m = re.fullmatch(r"Timing: (.*) \(([^()]*)\)\.", r)
    if m:
        return f"Current buying signal: {m[1]} ({_month(m[2])})."
    return plain(r, org, principal, matrix, outcome)


def _month(date) -> str:
    try:
        return datetime.strptime(str(date)[:7], "%Y-%m").strftime("%B %Y")
    except ValueError:
        return str(date or "no date")


def _proven(go: list[dict], org, principal, matrix, outcome) -> list[str]:
    needs = {n.get("id"): n for n in (matrix or {}).get("needs") or []}
    services = {s.get("id"): s for s in (matrix or {}).get("services") or []}
    out = []
    for g in go or []:
        kind, item = g.get("kind"), g.get("item")
        need = needs.get(item) or {}
        if kind == "match" and need:
            svc = services.get((need.get("match") or {}).get("service_id"))
            label = (need.get("match") or {}).get("label")
            if svc:
                tail = " (full match)" if label == "Direct" else " (partial match)"
                out.append(f"{_service(svc.get('statement'))} for: {need.get('statement')}{tail}")
                continue
        if kind == "need" and need:
            what = "Stated priority" if need.get("kind") == "stated_priority" else "Need"
            out.append(f"{what} of {org}: {need.get('statement')}")
            continue
        if kind == "timing":
            st = g.get("statement") or _lookup(matrix, outcome, item)
            if st:
                out.append(f"Buying signal: {st} ({g.get('month') or 'no date'})")
                continue
        if kind == "deal_breaker" and item == "size":
            size = ((outcome or {}).get("deal_breakers") or {}).get("size") or {}
            if size.get("figure") is not None:
                out.append(f"Company size: about {int(size['figure']):,} employees")
                continue
        if kind == "requirement" and str(g.get("claim_id") or "").endswith(":seller"):
            st = _lookup(matrix, outcome, item)
            if st:
                out.append(f"{principal} meets the requirement: {st}")
                continue
        text = re.sub(r"^Confirmed( client [a-z ]+)?(, found by the Researcher)?:\s*", "",
                      str(g.get("text") or ""))  # fmt: skip
        if text:
            out.append(plain(text, org, principal, matrix, outcome))
    return out


def _open(hold: list[dict], org, principal, matrix, outcome) -> list[str]:
    needs = {n.get("id"): n for n in (matrix or {}).get("needs") or []}
    services = {s.get("id"): s for s in (matrix or {}).get("services") or []}
    out = []
    for h in hold or []:
        kind, item, status = h.get("kind"), h.get("item"), h.get("status")
        text = str(h.get("text") or "")
        st = _lookup(matrix, outcome, item)
        if h.get("basis") == "rule":
            if kind == "deal_breaker":
                w = CHECKS.get(item, "a deal-breaker")
                out.append(
                    f"Deal-breaker proven: {w}" if status == "proven"
                    else f"{w[0].upper() + w[1:]} check: {STATUS.get(status, 'not settled yet')}"
                )  # fmt: skip
            elif kind == "requirement":
                how = (f"not met by {principal}, with no plan" if "no stated plan" in text
                       else STATUS.get(status, str(status).replace("_", " ")))  # fmt: skip
                out.append(f"Supplier requirement {how}: {st or text.partition(': ')[2]}")
            elif kind == "need_match":
                out.append(f"No stated priority of {org} is fully met by {principal}")
            elif kind == "unconfirmed":
                what = "Buying signal" if "timing signal" in text else "Full match"
                out.append(f"{what} not confirmed by a second model: {st or 'not recorded'}")
            elif kind == "rule":
                out.append(reason_words(outcome, org, principal, matrix).rstrip("."))
            continue
        need = needs.get(item) or {}
        if kind == "match" and need:
            svc = services.get((need.get("match") or {}).get("service_id"))
            what = f"{_service(svc.get('statement'))} for: {need.get('statement')}" if svc else (
                need.get("statement"))  # fmt: skip
            out.append(f"Match not confirmed: {what}")
        elif kind in ("need", "timing", "requirement") and st:
            out.append(f"Not confirmed: {st}")
        else:
            body = re.sub(r"^(Confirmed|Not supported):\s*", "", text)
            out.append("Not confirmed: " + plain(body, org, principal, matrix, outcome))
    return out


def _list(label: str, items: list[str], limit: int) -> str:
    items = [_cut(i) for i in dict.fromkeys(i for i in items if i)][:limit]
    return (label + ":\n" + "\n".join(f"- {i}" for i in items)) if items else ""


def _date(iso) -> str:
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return ""
    return f"{d.day} {d.strftime('%B %Y')}"


def build_description(
    outcome: dict,
    check_status: str,
    *,
    org: str = "",
    principal: str = "",
    run_id: str = "",
    matrix: dict | None = None,
    cross_check: dict | None = None,
    questions: list[dict] | None = None,
    decision: dict | None = None,
    override: dict | None = None,
) -> str:
    """The lead's Description for an outcome run (decision 0012), for a salesperson."""
    from edge.run_view import reasons

    org = org or "The prospect"
    principal = principal or "your company"
    o = outcome or {}
    r = reasons(cross_check, matrix, o)
    rules_outcome = o.get("outcome") or "Not recorded"
    if override and override.get("outcome"):
        head = [
            f"Outcome: {override['outcome']} (changed by the approver; the rules gave {rules_outcome})",
            f"Reason for the change: {_cut(override.get('reason'), 400)}",
        ]
    else:
        head = [f"Outcome: {rules_outcome}"]
    approved = ""
    if decision and decision.get("decision") == "approve":
        who = ", ".join(x for x in (decision.get("actor"), _date(decision.get("created_at"))) if x)
        approved = f"Approved by: {who}" if who else ""
    asks = [
        plain(q.get("question"), org, principal, matrix, o, model=True)
        for q in questions or []
        if q.get("question")
    ]
    check = CHECK_STATUS.get(check_status, f"Cross-check: {check_status or 'not recorded'}")
    tail = [check, f"Run ID: {run_id}" if run_id else ""]

    why = reason_words(o, org, principal, matrix) if o.get("reason") else ""

    def compose(limit: int) -> str:
        lines = [
            *head,
            f"Why: {_cut(why, 400)}" if why else "",
            _list("Proven", _proven(r.get("go_ahead") or [], org, principal, matrix, o), limit),
            _list("Still open", _open(r.get("hold_back") or [], org, principal, matrix, o), limit),
            _list("Ask first", asks, min(limit, MAX_QUESTIONS)),
            approved,
            *tail,
        ]
        return "\n".join(x for x in lines if x)

    text = compose(MAX_ITEMS)
    for limit in (3, 2, 1, 0):  # shorten the lists before ever cutting the run id
        if len(text) <= DESCRIPTION_LIMIT:
            break
        text = compose(limit)
    if len(text) > DESCRIPTION_LIMIT:
        end = "\n".join(x for x in tail if x)
        text = text[: DESCRIPTION_LIMIT - len(end) - 2].rstrip() + "…\n" + end
    return text
