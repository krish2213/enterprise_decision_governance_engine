"""Stored facts in words for a person, and the Zoho lead's Description.

`lead_parts` builds the Description once, as data (owner, 2027-01-02, decision 0022): the
outcome, one reason, what is confirmed, what is still to be confirmed and who approved it.
`description_text` makes the plain text from it, so the preview, Zoho and the PDF cannot
differ. No company name, employee number, question, quote, score, code or run id goes in.
No model call.
"""

from __future__ import annotations

import re
from datetime import datetime

from edge.client_words import client_safe
from edge.local_time import day

LINE = 80  # characters in one line of the Description
MAX_LINES = 3  # per list
BULLET = "\u2022 "

CHECKS = {"size": "company size", "regulation": "regulations", "distress": "financial distress"}
STATUS = {
    "not_found": "no proof found",
    "not_applicable": "does not apply",
    "not_met": "not met",
    "unknown": "not proven yet",
    "disputed": "disputed",
}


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


# ── the lead's Description ──
_LEGAL = re.compile(r"[\s,]+(?:inc|corp|corporation|co|company|ltd|limited|pvt|private|llc|plc|"
                    r"gmbh|ag|sa|nv|bv)\.?$", re.I)  # fmt: skip
_HEADCOUNT = re.compile(
    r"\d[\d,.]*\s*(?:\w+\s+)?(?:employees|staff|people|workers)|headcount", re.I
)
ORDER = ("need", "timing", "rule", "fit", "check")  # confirmed: the most important first
OPEN_ORDER = ("rule", "fit", "need", "timing", "check")


def cut_at_word(text: str, n: int) -> str:
    """One line of at most `n` characters, cut between words."""
    text = " ".join(str(text or "").split())
    if len(text) <= n:
        return text
    short = text[: n - 1]
    if text[n - 1] != " " and " " in short:
        short = short.rsplit(" ", 1)[0]
    return short.rstrip(" ,;:.\u2013-") + "\u2026"


def _without_names(text: str, org: str, principal: str) -> str:
    """The text without either company's name."""
    for name, role in ((org, "the company"), (principal, "the seller")):
        name = " ".join(str(name or "").split())
        short = name
        while _LEGAL.search(short):
            short = _LEGAL.sub("", short)
        for n in dict.fromkeys((name, short)):
            if len(n) > 1:
                text = re.sub(rf"(?<!\w){re.escape(n)}(?=\W|$)", role, text, flags=re.I)
    return re.sub(r"\bthe the (company|seller)\b", r"the \1", text, flags=re.I)


def crm_text(text: str | None, org: str, principal: str) -> str:
    """A line fit for the lead record: no names, quotation marks or final full stop."""
    text = re.sub(r"[\u201c\u201d\"]", "", " ".join(str(text or "").split()))
    text = _without_names(text, org, principal).strip().rstrip(" .")
    return text[:1].upper() + text[1:]


def short_line(r: dict, side: str, matrix: dict, outcome: dict) -> tuple[str, str] | None:
    """(group, line) for one reason (edge/run_view.reasons), or None when it has no place in
    the lead record: an employee number, or something that is settled against the prospect."""
    kind, item = r.get("kind"), r.get("item")
    need = next((n for n in matrix.get("needs") or [] if n.get("id") == item), {})
    st = _lookup(matrix, outcome, item)
    service = _lookup(matrix, outcome, (need.get("match") or {}).get("service_id"))
    fit = f"{_service(service)} for: {need.get('statement')}" if service and need else st
    if side == "for":
        if kind == "need" and st:
            return "need", st
        if kind == "timing" and (r.get("statement") or st):
            month = f", {r['month']}" if r.get("month") else ""
            return "timing", f"{_service(r.get('statement') or st)}{month}"
        if kind == "match" and fit:
            return "fit", fit
        if kind == "requirement" and st:
            return "rule", f"Meets the supplier rule: {st}"
        if kind == "deal_breaker" and item != "size":
            return "check", f"No problem found with {CHECKS.get(item, 'the checks')}"
        return None
    if kind == "requirement" and st:
        rows = outcome.get("requirements") or []
        gating = next((x.get("gating") for x in rows if x.get("id") == item), None)
        return None if gating == "deal_breaker" else ("rule", f"Supplier rule: {st}")
    if kind == "need_match":
        return "fit", "Product fit with a stated priority"
    if kind == "match" or (kind == "unconfirmed" and not str(item).startswith("timing")):
        return ("fit", f"Product fit: {fit}") if fit else None
    if kind in ("timing", "unconfirmed") and st:
        return "timing", f"Timing: {st}"
    if kind == "need" and st:
        return "need", f"Need: {st}"
    if kind == "deal_breaker":
        status = ((outcome.get("deal_breakers") or {}).get(item) or {}).get("status")
        name = CHECKS.get(item)
        return ("check", name[0].upper() + name[1:]) if name and status != "proven" else None
    return None


def _pick(rows: list[dict], order: tuple, used: set[str]) -> list[str]:
    """Up to three lines: the best of each group first, then the rest, shown in `order`."""
    groups = {g: [r["crm"] for r in rows if r["group"] == g] for g in order}
    ranked = [(i, order.index(g), line) for g in order for i, line in enumerate(groups[g])]
    chosen = []
    for _, place, line in sorted(ranked, key=lambda x: x[:2]):
        if line.casefold() not in used and len(chosen) < MAX_LINES:
            used.add(line.casefold())
            chosen.append((place, line))
    return [line for _, line in sorted(chosen, key=lambda x: x[0])]


def lead_parts(
    view: dict,
    org: str,
    principal: str,
    *,
    known: str = "",
    outcome: str | None = None,
    decision: dict | None = None,
    override: dict | None = None,
) -> dict:
    """The Description as data. `view`: edge/result_view.load. `outcome`: the one recorded
    for an analysis from before decision 0012, which has no reasons."""
    label = str((override or {}).get("outcome") or view["outcome"] or outcome or "").capitalize()
    own = " ".join(str((override or {}).get("reason") or "").split())
    reason = own or cut_at_word(crm_text(view["basis"], org, principal), LINE - len("Reason: "))
    if reason and not own and not reason.endswith("\u2026"):
        reason += "."

    def lines(side: str) -> list[dict]:
        out = []
        for r in view["lead_rows"][side]:
            for text in (r.get("crm_line"), r["plain_line"]):  # the written one, then code's
                line = crm_text(text, org, principal)
                if line and client_safe(line, known) and not _HEADCOUNT.search(line):
                    out.append({"group": r["group"], "crm": cut_at_word(line, LINE - len(BULLET))})
                    break
        return out

    used: set[str] = set()
    approved = ""
    if decision and decision.get("decision") == "approve":
        when = day(decision.get("created_at"))
        room = LINE - len("Approved by: ") - (len(when) + 2 if when else 0)
        who = cut_at_word(decision.get("actor"), room)
        approved = ", ".join(x for x in (who, when) if x)
    return {
        "outcome": label,
        "reason": reason,
        "confirmed": _pick(lines("for"), ORDER, used),
        "to_be_confirmed": _pick(lines("against"), OPEN_ORDER, used),
        "approved_by": approved,
    }


def description_text(parts: dict) -> str:
    """The Description Zoho receives: the parts in order, one empty line between them."""

    def rows(label: str, items: list[str]) -> str:
        return "\n".join([label, *(BULLET + i for i in items)]) if items else ""

    return "\n\n".join(
        x
        for x in (
            parts.get("outcome") and f"Outcome: {parts['outcome']}",
            parts.get("reason") and f"Reason: {parts['reason']}",
            rows("Confirmed:", parts.get("confirmed") or []),
            rows("To be confirmed:", parts.get("to_be_confirmed") or []),
            parts.get("approved_by") and f"Approved by: {parts['approved_by']}",
        )
        if x
    )
