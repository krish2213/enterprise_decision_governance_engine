"""The qualification outcome (decision 0012, E2 step 5). Deterministic; no LLM.

Reads only the verified need matrix (`edge.needs.build_need_matrix`), which source kinds the
run collected, which fetches failed, and the items a review disputed. Applies six ordered
rules and stops at the first that matches; agents never set the outcome. Missing facts that
do not decide the outcome are listed as gaps. No weights, thresholds or similarity scores.

| Order | Condition | Outcome |
| 1 | A deal-breaker is proven and not contradicted, including a mandatory supplier requirement the seller does not meet (whole deal, no stated plan) | Do Not Pursue |
| 2 | No proven client need, or no proven principal service | Insufficient Evidence |
| 3 | Every need is labelled None | Do Not Pursue |
| 4 | No Direct match on a stated priority, or a deal-breaker check or mandatory supplier requirement unresolved (a generic conduct clause never blocks unless the seller is known not to meet it) | Qualify Further |
| 5 | No dated timing signal within the timing window | Monitor |
| 6 | Everything else | Pursue |
"""

from __future__ import annotations

import copy
import re

RUBRIC_VERSION = "5"  # 1 = the weighted score; 2 = decision 0012; 3 = Pursue needs the
# cross-check to confirm a Direct match and a timing signal (owner, 2026-12-25); 4 = supplier
# requirements are checked apart from needs and can gate (owner, 2026-12-26); 5 = only a
# requirement that names something specific can block: a generic conduct clause is shown as
# "Confirm in the contract" (owner, 2026-12-27, decision 0016)

PURSUE = "Pursue"
QUALIFY = "Qualify Further"
MONITOR = "Monitor"
DO_NOT_PURSUE = "Do Not Pursue"
INSUFFICIENT = "Insufficient Evidence"
OUTCOMES = (PURSUE, QUALIFY, MONITOR, DO_NOT_PURSUE, INSUFFICIENT)
# What each outcome means, in the words the pages show (owner, 2027-01-02).
MEANINGS = {
    PURSUE: "Strong fit, ready for your sales team",
    QUALIFY: "Promising lead with points to confirm",
    MONITOR: "Good fit, better timing to come",
    INSUFFICIENT: "More information needed to decide",
    DO_NOT_PURSUE: "Not the right fit at this time",
}

RULES = {
    1: (
        DO_NOT_PURSUE,
        "A deal-breaker is proven and not contradicted, or a mandatory supplier requirement "
        "for the whole deal is not met with no stated plan to meet it.",
    ),
    2: (INSUFFICIENT, "No proven client need, or no proven principal service."),
    3: (DO_NOT_PURSUE, "Every client need is labelled None."),
    4: (
        QUALIFY,
        "No Direct match on a stated priority, or a deal-breaker check or mandatory supplier "
        "requirement is unknown, disputed or not yet met.",
    ),
    5: (MONITOR, "No dated timing signal within the timing window."),
    6: (
        PURSUE,
        "A stated priority matches directly, no deal-breaker, and the timing is current; "
        "the match and the timing are confirmed by the cross-check.",
    ),
}

# A check is unknown only when its sources failed or were never collected (decision 0012):
# the source kinds that can answer it, and the fetch stages whose failure leaves it open.
SIZE_KINDS = {"client_doc", "web_company_size_and_scale", "web_company_overview"}
REGULATION_KINDS = {"client_doc", "web_enterprise_procurement_context"}
DISTRESS_KINDS = {"news", "web_financial_health_signals"}

_FIGURE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|million|m)?\b", re.I)
_SCALE = {"k": 1_000, "thousand": 1_000, "m": 1_000_000, "million": 1_000_000}
# A count of these is not a headcount (live run 9c59d500 filed "over 18,000 restaurants"
# as employees); "40 stores" must never prove a company too small.
_NOT_PEOPLE = re.compile(
    r"\b(restaurants?|locations?|stores?|outlets?|sites?|branch(es)?|franchises?|units?"
    r"|markets?|countries|customers?|clients?|members?hips?|users?|patients?|beds?)\b",
    re.I,
)


def headcount(value: str, quote: str) -> int | None:
    """The first figure in a stated headcount, if that figure also appears in its quote.
    None when the value counts something other than people (restaurants, stores...)."""
    if _NOT_PEOPLE.search(value or ""):
        return None
    m = _FIGURE.search(value or "")
    if not m:
        return None
    token = m[1].replace(",", "")
    if token not in (quote or "").replace(",", ""):
        return None
    return int(float(token) * _SCALE.get((m[2] or "").lower(), 1))


def _norm(text: str) -> str:
    return " ".join((text or "").casefold().split())


def _unknown(kinds: set[str], present: set[str], failed: set[str], stages: set[str]) -> bool:
    return not (kinds & present) and bool(failed & stages)


def _size(m, facts, present, failed):
    minimum = (m.get("deal_breaker_settings") or {}).get("min_employees") or {}
    floor = minimum.get("value")
    figures = [
        (n, f)
        for f in facts
        if f.get("kind") == "employees"
        if (n := headcount(f.get("value", ""), f.get("quote", ""))) is not None
    ]
    base = {"minimum": floor, "minimum_source": minimum.get("source")}
    if not figures:
        status = "unknown" if _unknown(SIZE_KINDS, present, failed, {"search"}) else "not_found"
        return base | {"status": status, "figure": None}
    n, f = max(figures, key=lambda x: x[0])
    proven = floor is not None and n < floor
    return base | {
        "status": "proven" if proven else "clear",
        "figure": n,
        "source_id": f.get("source_id"),
        "quote": f.get("quote"),
    }


def _regulation(m, facts, present, failed):
    regs = (m.get("deal_breaker_settings") or {}).get("unsupported_regulations") or {}
    values = [v for v in regs.get("values") or [] if _norm(v)]
    if not values:
        return {"status": "not_applicable", "unsupported": []}
    for f in (f for f in facts if f.get("kind") == "regulation"):
        stated = _norm(f.get("value", ""))
        hit = next((v for v in values if _norm(v) in stated or stated in _norm(v)), None)
        if stated and hit:
            return {
                "status": "proven",
                "unsupported": values,
                "regulation": hit,
                "source_id": f.get("source_id"),
                "quote": f.get("quote"),
            }
    status = "unknown" if _unknown(REGULATION_KINDS, present, failed, {"search"}) else "clear"
    return {"status": status, "unsupported": values}


def _distress(facts, present, failed):
    mentions = [f for f in facts if f.get("kind") == "financial_distress"]
    dated = [f for f in mentions if f.get("date")]
    if dated:
        f = dated[0]
        return {
            "status": "proven",
            "date": f.get("date"),
            "source_id": f.get("source_id"),
            "quote": f.get("quote"),
        }, mentions
    if _unknown(DISTRESS_KINDS, present, failed, {"news", "search"}):
        return {"status": "unknown"}, mentions
    return {"status": "clear"}, mentions


def _requirement_states(m: dict, disputed: set[str], assume: dict[str, str]) -> list[dict]:
    """Each supplier requirement with its status (met, not_met, unknown or disputed) and
    what it does to the outcome: deal_breaker (mandatory, whole deal, proven not met, no
    stated plan), open (any other unresolved mandatory one) or none (met, or preferred).
    A generic conduct clause (`clause.kind` generic, edge.needs.clause_kind) that the
    seller is not known to fail never gates: it is marked `contract` ("Confirm in the
    contract"). A requirement without a stored clause kind gates as before."""
    out = []
    for r in m.get("requirements") or []:
        rid, status, plan = r.get("id"), r.get("status") or "unknown", bool(r.get("plan"))
        if rid in assume:
            status, plan = assume[rid], False
        elif rid in disputed:
            status = "disputed"
        generic = (r.get("clause") or {}).get("kind") == "generic"
        contract = r.get("level") == "mandatory" and generic and status not in ("met", "not_met")
        if r.get("level") != "mandatory" or status == "met" or contract:
            gating = "none"
        elif status == "not_met" and r.get("scope") == "all" and not plan:
            gating = "deal_breaker"
        else:
            gating = "open"
        keep = ("id", "statement", "standard", "level", "scope", "basis", "credential_id",
                "scope_confirmed", "clause")  # fmt: skip
        out.append({k: r.get(k) for k in keep} | {"status": status, "plan": plan,
                                                  "gating": gating, "contract": contract})  # fmt: skip
    return out


def decide(
    matrix: dict,
    source_kinds: set[str],
    failed_stages: set[str],
    disputed: set[str] | None = None,
    confirmed: set[str] | None = None,
) -> dict:
    """The outcome (see `_decide`), plus `could_change`: the open items that, settled one
    way or the other, would change it."""
    result = _decide(matrix, source_kinds, failed_stages, disputed, confirmed)
    result["could_change"] = could_change(
        matrix, source_kinds, failed_stages, disputed, confirmed, result
    )
    return result


def _decide(
    matrix: dict,
    source_kinds: set[str],
    failed_stages: set[str],
    disputed: set[str] | None = None,
    confirmed: set[str] | None = None,
    assume: dict[str, str] | None = None,
) -> dict:
    """The outcome, the rule that fired and why, each deal-breaker check, and the gaps.

    `disputed` holds need ids ("N1"), deal-breaker names ("size", "regulation", "distress")
    and timing signals ("timing:0") that a review contradicted with a verified quote; a
    disputed item cannot count towards Pursue or prove a deal-breaker.

    `confirmed` holds the items whose claims the cross-check judged supported. None means
    the cross-check has not run yet (the outcome before it). Once it has run, Pursue needs
    a confirmed Direct stated-priority match and a confirmed timing signal; otherwise the
    run gets the outcome it would have without them (owner, 2026-12-25).

    `assume` sets deal-breaker check statuses by name; only `could_change` uses it."""
    m, disputed = matrix or {}, set(disputed or ())
    facts = m.get("facts") or []
    present, failed = set(source_kinds), set(failed_stages)

    size = _size(m, facts, present, failed)
    regulation = _regulation(m, facts, present, failed)
    distress, distress_mentions = _distress(facts, present, failed)
    checks = {"size": size, "regulation": regulation, "distress": distress}
    for name, check in checks.items():
        if name in disputed and check["status"] != "not_applicable":
            check["status"] = "disputed"
    for name, status in (assume or {}).items():
        if name in checks:
            checks[name]["status"] = status
    requirements = _requirement_states(
        m, disputed, {k: v for k, v in (assume or {}).items() if k not in checks}
    )
    blocking = [r for r in requirements if r["gating"] == "deal_breaker"]
    open_reqs = [r for r in requirements if r["gating"] == "open"]

    # A disputed need is still a verified need (rule 2), but its label is uncertain: it
    # cannot count towards Pursue (rule 4) and cannot make every need None (rule 3). A need
    # the Researcher found that the cross-check did not confirm is left out entirely.
    needs = [n for n in m.get("needs") or [] if not n.get("unconfirmed")]
    undisputed = [n for n in needs if n.get("id") not in disputed]
    services = m.get("services") or []
    labels = [(n.get("match") or {}).get("label") for n in needs]
    signals = (m.get("timing") or {}).get("signals") or []
    current = [
        s for i, s in enumerate(signals) if s.get("within_window") and f"timing:{i}" not in disputed
    ]

    if any(c["status"] == "proven" for c in checks.values()) or blocking:
        rule = 1
        proven = [k for k, c in checks.items() if c["status"] == "proven"]
        proven += [f"supplier requirement {r['id']} not met ({r['statement']})" for r in blocking]
        reason = "Proven: " + ", ".join(proven)
    elif not needs or not services:
        rule = 2
        reason = f"{len(needs)} proven client need(s), {len(services)} proven service(s)."
    elif len(undisputed) == len(needs) and all(label == "None" for label in labels):
        rule = 3
        reason = f"All {len(needs)} need(s) are labelled None."
    elif (
        not any(
            (n.get("match") or {}).get("label") == "Direct" and n.get("kind") == "stated_priority"
            for n in undisputed
        )
        or any(c["status"] in ("unknown", "disputed") for c in checks.values())
        or open_reqs
    ):
        rule = 4
        open_checks = [k for k, c in checks.items() if c["status"] in ("unknown", "disputed")]
        if open_checks:
            reason = f"Deal-breaker check(s) open: {', '.join(open_checks)}."
        elif open_reqs:
            reason = (
                "Mandatory supplier requirement(s) unresolved: "
                + ", ".join(f"{r['id']} ({r['status']})" for r in open_reqs)
                + "."
            )
        else:
            reason = "No stated priority has a Direct match."
    elif not current:
        rule = 5
        reason = f"No dated timing signal in the last {(m.get('timing') or {}).get('window_months')} months."
    else:
        rule = 6
        reason = f"Timing: {current[0].get('statement')} ({current[0].get('date')})."
    unconfirmed: list[dict] = []
    if rule == 6 and confirmed is not None:
        direct = [
            n.get("id")
            for n in undisputed
            if (n.get("match") or {}).get("label") == "Direct"
            and n.get("kind") == "stated_priority"
        ]
        timing = [f"timing:{i}" for i, s in enumerate(signals) if s in current]
        if not set(direct) & confirmed:
            rule, reason = 4, "No Direct stated-priority match is confirmed by the cross-check."
            unconfirmed = [
                {
                    "kind": "unconfirmed",
                    "id": i,
                    "text": f"{i}: Direct match not confirmed by the cross-check.",
                }
                for i in direct
            ]
        elif not set(timing) & confirmed:
            rule, reason = 5, "No timing signal in the window is confirmed by the cross-check."
            unconfirmed = [
                {
                    "kind": "unconfirmed",
                    "id": i,
                    "text": f"{i}: timing signal not confirmed by the cross-check.",
                }
                for i in timing
            ]

    outcome, rule_text = RULES[rule]
    return {
        "rubric_version": RUBRIC_VERSION,
        "outcome": outcome,
        "rule": rule,
        "rule_text": rule_text,
        "reason": reason,
        "counts": {
            label.lower(): sum(lbl == label for lbl in labels)
            for label in ("Direct", "Partial", "None", "Unknown")
        },
        "deal_breakers": checks,
        "requirements": requirements,
        "timing_in_window": len(current),
        "disputed": sorted(disputed),
        "gaps": _gaps(m, needs, labels, size, distress_mentions, distress, signals, disputed)
        + _requirement_gaps(requirements)
        + unconfirmed,
    }


def subject(matrix: dict, item: str | None) -> str:
    """What an item is about, in words: a need's or timing signal's statement, or the
    deal-breaker check's name. Lets a reader (or the Outreach Strategist) see what an id
    such as "N1" refers to."""
    if not item:
        return ""
    for n in (matrix or {}).get("needs") or []:
        if n.get("id") == item:
            return n.get("statement") or ""
    for r in (matrix or {}).get("requirements") or []:
        if r.get("id") == item:
            return r.get("statement") or ""
    if item.startswith("timing:") and item[7:].isdigit():
        signals = ((matrix or {}).get("timing") or {}).get("signals") or []
        i = int(item[7:])
        return signals[i].get("statement") or "" if i < len(signals) else ""
    return {
        "size": "client size",
        "regulation": "regulations",
        "distress": "financial distress",
    }.get(item, "")


def _requirement_gaps(requirements: list[dict]) -> list[dict]:
    """Supplier requirements not met or not known: mandatory ones gate (rule 1 or 4),
    preferred ones are shown only."""
    gaps = []
    for r in requirements:
        if r.get("contract"):
            gaps.append(
                {
                    "kind": "requirement",
                    "id": r["id"],
                    "contract": True,
                    "text": f"{r['id']} (Confirm in the contract: a general conduct clause, "
                    f"{r['status']}; does not gate): {r['statement']}",
                }
            )
            continue
        if r["status"] == "met" and r.get("scope_confirmed") is False:
            gaps.append(
                {
                    "kind": "requirement",
                    "id": r["id"],
                    "text": f"{r['id']} (met, self-declared; region or scope not confirmed by "
                    f"the seller's text; does not gate): {r['statement']}",
                }
            )
            continue
        if r["status"] == "met" or r["status"] == "disputed":
            continue  # met: nothing missing; disputed: listed with the disputes
        if r["level"] == "mandatory":
            how = {
                "deal_breaker": "not met, no stated plan",
                "open": "not met, plan stated"
                if r["plan"]
                else ("not met for part of the deal" if r["status"] == "not_met" else "unknown"),
            }.get(r["gating"], r["status"])
        else:
            how = f"preferred, {r['status'].replace('_', ' ')}; does not gate"
        gaps.append(
            {"kind": "requirement", "id": r["id"], "text": f"{r['id']} ({how}): {r['statement']}"}
        )
    return gaps


def _gaps(m, needs, labels, size, distress_mentions, distress, signals, disputed) -> list[dict]:
    """Open facts that do not change the outcome, so the approver sees what is missing."""
    gaps = []
    for n, label in zip(needs, labels, strict=True):
        if label in ("Unknown", "Partial"):
            gaps.append(
                {
                    "kind": "need",
                    "id": n.get("id"),
                    "text": f"{n.get('id')} is {label}: {n.get('statement')}",
                }
            )
    for item in sorted(disputed):
        about = subject(m, item)
        gaps.append(
            {
                "kind": "disputed",
                "id": item,
                "text": f"{item} is disputed (by the review, the cross-check or the Researcher)."
                + (f" {item}: {about}" if about else ""),
            }
        )
    if size["status"] == "not_found":
        gaps.append(
            {
                "kind": "size",
                "text": "No quoted headcount; the minimum client size is not checked against a figure.",
            }
        )
    if distress["status"] == "clear" and distress_mentions:
        gaps.append(
            {
                "kind": "distress",
                "text": "Distress is mentioned without a date; a dated filing, default or going-concern warning would be needed to prove it.",
            }
        )
    for i, s in enumerate(signals):
        if not s.get("within_window") and not s.get("date"):
            gaps.append(
                {"kind": "timing", "id": f"timing:{i}", "text": f"Undated: {s.get('statement')}"}
            )
    dropped = len(m.get("dropped") or [])
    if dropped:
        gaps.append(
            {
                "kind": "verification",
                "text": f"{dropped} item(s) failed verification and were left out.",
            }
        )
    return gaps


def _with_need(matrix: dict, need_id: str, **change) -> dict:
    m = copy.deepcopy(matrix)
    for n in m.get("needs") or []:
        if n.get("id") == need_id:
            if "label" in change:
                n["match"] = (n.get("match") or {}) | {"label": change["label"]}
            if "kind" in change:
                n["kind"] = change["kind"]
    return m


def _with_signal(matrix: dict, index: int | None) -> dict:
    """The matrix with one timing signal inside the window: an undated one, or (index None)
    a new dated signal."""
    m = copy.deepcopy(matrix)
    timing = m.setdefault("timing", {})
    signals = timing.setdefault("signals", [])
    if index is None:
        signals.append({"statement": "a new dated timing signal", "within_window": True})
    else:
        signals[index]["within_window"] = True
    return m


def could_change(
    matrix: dict,
    source_kinds: set[str],
    failed_stages: set[str],
    disputed: set[str] | None,
    confirmed: set[str] | None,
    base: dict,
) -> list[dict]:
    """What could change the outcome: each open item settled one way, one at a time, with
    the same six rules re-applied. Only settlements that change the outcome are listed.

    Open items: a disputed item cleared; an Unknown or Partial need found Direct or None;
    a Direct passing mention found to be a stated priority; an unknown deal-breaker check
    found clear or proven, or a missing headcount found below the minimum; an unconfirmed
    item confirmed by the cross-check; an undated timing signal dated inside the window,
    or, with none, a new dated signal. A settled item counts as confirmed (a person checked
    it). Items are not combined, so two changes needed
    together are not shown; the list explains the outcome, it does not search for one."""
    m, disputed = matrix or {}, set(disputed or ())
    confirmed_set = None if confirmed is None else set(confirmed)
    tries: list[tuple[str, str, str, dict]] = []  # kind, item, condition, _decide kwargs

    for item in sorted(disputed):
        tries.append(
            ("disputed", item, f"{item} is cleared of its dispute", {"disputed": disputed - {item}})
        )
    for n in m.get("needs") or []:
        nid, label = n.get("id"), (n.get("match") or {}).get("label")
        if nid in disputed:
            # A disputed Partial or Unknown need may still be found Direct or None once
            # checked (run 9c59d500: the review and the cross-check both said N2 was more
            # than Partial); the check also clears its dispute.
            if label in ("Unknown", "Partial"):
                for to in ("Direct", "None"):
                    tries.append(
                        (
                            "need",
                            nid,
                            f"{nid} (disputed, {label}) is checked and found {to}",
                            {"matrix": _with_need(m, nid, label=to), "disputed": disputed - {nid}},
                        )
                    )
            continue
        if label in ("Unknown", "Partial"):
            for to in ("Direct", "None"):
                tries.append(
                    (
                        "need",
                        nid,
                        f"{nid} ({label}) is found {to}",
                        {"matrix": _with_need(m, nid, label=to)},
                    )
                )
        elif label == "Direct" and n.get("kind") != "stated_priority":
            tries.append(
                (
                    "need",
                    nid,
                    f"{nid} (Direct, passing mention) is confirmed as a stated priority",
                    {"matrix": _with_need(m, nid, kind="stated_priority")},
                )
            )
    for name, check in base.get("deal_breakers", {}).items():
        if check.get("status") == "unknown":
            for to in ("clear", "proven"):
                tries.append(
                    ("check", name, f"the {name} check is found {to}", {"assume": {name: to}})
                )
        elif name == "size" and check.get("status") == "not_found" and check.get("minimum"):
            tries.append(
                (
                    "check",
                    name,
                    f"a quoted headcount is below the minimum of {check['minimum']}",
                    {"assume": {name: "proven"}},
                )
            )
    for r in base.get("requirements") or []:
        if r["level"] != "mandatory" or r["status"] in ("met", "disputed"):
            continue
        rid = r["id"]
        tries.append(
            ("requirement", rid, f"the seller is found to meet {rid}", {"assume": {rid: "met"}})
        )
        if r["status"] == "unknown":
            tries.append(
                (
                    "requirement",
                    rid,
                    f"the seller is found not to meet {rid}, with no plan",
                    {"assume": {rid: "not_met"}},
                )
            )
    for gap in base.get("gaps") or []:
        if gap.get("kind") == "unconfirmed" and confirmed_set is not None:
            item = gap.get("id")
            tries.append(
                (
                    "unconfirmed",
                    item,
                    f"the cross-check confirms {item}",
                    {"confirmed": confirmed_set | {item}},
                )
            )
    signals = (m.get("timing") or {}).get("signals") or []
    undated = [i for i, s in enumerate(signals) if not s.get("within_window") and not s.get("date")]
    for i in undated:
        item = f"timing:{i}"
        kw = {"matrix": _with_signal(m, i)}
        if confirmed_set is not None:
            kw["confirmed"] = confirmed_set | {item}
        tries.append(("timing", item, f"{item} is dated inside the timing window", kw))
    if base.get("rule") == 5 and not undated:
        item = f"timing:{len(signals)}"
        kw = {"matrix": _with_signal(m, None)}
        if confirmed_set is not None:
            kw["confirmed"] = confirmed_set | {item}
        tries.append(("timing", None, "a dated timing signal inside the window is found", kw))

    changes = []
    for kind, item, condition, kw in tries:
        args = {"matrix": m, "disputed": disputed, "confirmed": confirmed_set} | kw
        if confirmed_set is not None and item and kind in ("disputed", "need", "timing"):
            # settled by a person checking it, so it also counts as confirmed
            args["confirmed"] = set(args["confirmed"]) | {item}
        r = _decide(args.pop("matrix"), source_kinds, failed_stages, **args)
        if r["outcome"] != base.get("outcome"):
            changes.append(
                {
                    "kind": kind,
                    "item": item,
                    "if": condition,
                    "outcome": r["outcome"],
                    "rule": r["rule"],
                    "subject": subject(m, item),
                    "text": f"If {condition}: {r['outcome']} (rule {r['rule']}).",
                }
            )
    return changes
