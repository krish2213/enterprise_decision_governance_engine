"""The open items of an outcome, what to ask about them on the first call, and the code
checks on a drafted outreach. Pure code."""

from __future__ import annotations

import re

from edge.outcome import DO_NOT_PURSUE, INSUFFICIENT, MONITOR, PURSUE, QUALIFY, subject

MAX_QUESTIONS = 5


def _blocker(outcome: dict, matrix: dict | None):
    """A test for whether an item (kind, id) is behind the rule that fired."""
    o, m = outcome or {}, matrix or {}
    rule = o.get("rule")
    disputed = set(o.get("disputed") or [])
    reqs = o.get("requirements") or []
    checks = o.get("deal_breakers") or {}
    open_reqs = {r["id"] for r in reqs if r.get("gating") == "open"}
    breaking = {r["id"] for r in reqs if r.get("gating") == "deal_breaker"}
    open_checks = {k for k, c in checks.items() if c.get("status") in ("unknown", "disputed")}
    proven = {k for k, c in checks.items() if c.get("status") == "proven"}
    has_direct = any(
        (n.get("match") or {}).get("label") == "Direct"
        and n.get("kind") == "stated_priority"
        and n.get("id") not in disputed
        and not n.get("unconfirmed")
        for n in m.get("needs") or []
    )

    def test(kind: str | None, item: str | None) -> bool:
        item = str(item or "")
        if rule == 1:
            return item in breaking or item in proven
        if rule == 4:
            return (
                item in open_reqs
                or item in open_checks
                or kind == "unconfirmed"
                or (not has_direct and item.startswith("N"))
            )
        if rule == 5:
            return kind == "timing" or item.startswith("timing")
        if rule in (2, 3):
            return item.startswith("N") or kind == "need"
        return False

    return test


def _requirement_items(outcome: dict, matrix: dict | None, client_rejected: set[str]):
    """Open mandatory requirements as open items. Those quoted from the same sentence with
    the same question are combined into one. For one whose client-side claim the
    cross-check rejected, the question is whether the client requires it of suppliers."""
    gap_text = {g.get("id"): g["text"] for g in outcome.get("gaps") or [] if g.get("id")}
    cited = {r.get("id"): r for r in (matrix or {}).get("requirements") or []}
    groups: dict[tuple, list[dict]] = {}
    for r in outcome.get("requirements") or []:
        if r.get("level") != "mandatory" or r.get("gating") == "none":
            continue
        rid = r["id"]
        asked = "client" if rid in client_rejected else r.get("status")
        src = cited.get(rid) or {}
        key = (asked, src.get("source_id"), src.get("quote")) if src.get("quote") else (rid,)
        groups.setdefault(key, []).append(r)
    out = []
    for key, rs in groups.items():
        ids = [r["id"] for r in rs]
        what = "; ".join(r.get("statement") or "" for r in rs)
        if key[0] == "client":
            many = len(rs) > 1
            text = (
                f"{', '.join(ids)}: the evidence does not show whether the client requires "
                f"{'these' if many else 'this'} of its suppliers: {what}. Ask whether the "
                f"client requires {'them' if many else 'it'} of its suppliers."
            )
        elif len(rs) == 1:
            text = gap_text.get(ids[0]) or f"{ids[0]} ({rs[0].get('status')}): {what}"
        else:
            text = f"{', '.join(ids)} ({rs[0].get('status')}): {what}"
        out.append((ids, text))
    return out


def client_rejected_requirements(matrix: dict | None, cross_check: dict | None) -> set[str]:
    """Requirements whose client-side claim the cross-check rejected: the first call asks
    whether the client requires them (owner, 2026-12-26)."""
    req_ids = {r.get("id") for r in (matrix or {}).get("requirements") or []}
    return {
        v.get("id")
        for v in (cross_check or {}).get("verdicts") or []
        if v.get("supported") is False and v.get("id") in req_ids
    }


def _ranked_items(outcome: dict, matrix: dict | None, client_rejected) -> list[dict]:
    """open_items with each item's ids beside it (see open_items)."""
    o = outcome or {}
    blocks = _blocker(o, matrix)
    ranked: list[tuple[int, str, list[str]]] = []
    used: set[str] = set()
    for ids, text in _requirement_items(o, matrix, set(client_rejected)):
        ranked.append((0 if any(blocks("requirement", i) for i in ids) else 2, text, ids))
        used.update(ids)
    for c in o.get("could_change") or []:
        item = c.get("item")
        if not c.get("text") or (item and item in used):
            continue
        text = c["text"] + (f" ({item}: {c['subject']})" if c.get("subject") else "")
        ranked.append((0 if blocks(c.get("kind"), item) else 1, text, [item] if item else []))
        if item:
            used.add(item)
    for g in o.get("gaps") or []:
        item = g.get("id")
        if not g.get("text") or g.get("kind") == "verification" or (item and item in used):
            continue
        ranked.append((0 if blocks(g.get("kind"), item) else 2, g["text"], [item] if item else []))
        if item:
            used.add(item)
    seen, items = set(), []
    for _, text, ids in sorted(ranked, key=lambda x: x[0]):
        if text not in seen:
            seen.add(text)
            items.append({"id": f"Q{len(items) + 1}", "text": text, "items": ids})
    return items


def open_items(
    outcome: dict, matrix: dict | None = None, client_rejected: set[str] | frozenset = frozenset()
) -> list[dict]:
    """The outcome's open items, numbered Q1..Qn, in the order they block it (owner,
    2026-12-26): first the items behind the rule that fired, then what could change the
    outcome, then the other gaps. Each names what it is about; one item per subject.
    Failed verification is about EDGE's evidence, not the client, so it is left out."""
    return [
        {"id": i["id"], "text": i["text"]} for i in _ranked_items(outcome, matrix, client_rejected)
    ]


def question_changes(
    questions: list[dict],
    outcome: dict,
    matrix: dict | None = None,
    client_rejected: set[str] | frozenset = frozenset(),
) -> list[dict]:
    """Each stored first-call question with the item it is about and the outcome change
    stored for that item in `could_change` (owner, 2026-12-27). Matched by the open
    item's text; a question whose item has no stored change gets an empty list, so the
    UI never promises an outcome the rules did not compute. Only for analyses from before
    2027-01-02, whose outreach step wrote the questions."""
    by_text = {i["text"]: i["items"] for i in _ranked_items(outcome, matrix, client_rejected)}
    stored: dict[str, list[dict]] = {}
    for c in (outcome or {}).get("could_change") or []:
        if c.get("item") and c.get("outcome"):
            stored.setdefault(c["item"], []).append(
                {"if": c.get("if") or c.get("text"), "outcome": c["outcome"], "rule": c.get("rule")}
            )
    out = []
    for q in questions or []:
        ids = by_text.get(q.get("open_item")) or []
        changes = [ch for i in ids for ch in stored.get(i, [])]
        out.append(q | {"item": ", ".join(ids) or None, "changes": changes})
    return out


# ── what the first call should settle (owner, 2027-01-02, decision 0021) ──
_RANK = {PURSUE: 4, MONITOR: 3, QUALIFY: 2, INSUFFICIENT: 1, DO_NOT_PURSUE: 0}


def _item_kind(ids: list[str], text: str) -> str:
    item = ids[0] if ids else ""
    if item in ("size", "regulation", "distress"):
        return item
    if item.startswith("timing:"):
        return "timing"
    if item[:1] in ("N", "R") and item[1:].isdigit():
        return "need" if item[0] == "N" else "requirement"
    low = text.casefold()
    return "size" if "headcount" in low else "distress" if "distress" in low else "no_timing"


def question_items(outcome: dict, matrix: dict | None, client_rejected=frozenset()) -> list[dict]:
    """What to ask about on the first call, 1 to MAX_QUESTIONS, in the order the items block
    the outcome: {id, kind, about, outcome, facts}. `outcome` is the best one the rules
    stored for settling that item, or None. With no proven need, the need itself comes
    first; with nothing open, the next step is asked about."""
    o, m = outcome or {}, matrix or {}
    now = _RANK.get(o.get("outcome"), 0)
    changes: dict[str | None, list[str]] = {}
    for c in o.get("could_change") or []:
        if _RANK.get(c.get("outcome"), -1) > now:
            changes.setdefault(c.get("item"), []).append(c["outcome"])
    needs = {n.get("id"): n for n in m.get("needs") or []}
    disputed = set(o.get("disputed") or [])
    rows = []
    if not [n for n in needs.values() if not n.get("unconfirmed")]:
        rows.append({"kind": "no_need", "about": None, "outcome": None,
                     "facts": ["No need of the company is proven yet."]})  # fmt: skip
    for i in _ranked_items(o, m, client_rejected):
        ids = i["items"]
        kind = _item_kind(ids, i["text"])
        about = "; ".join(t for t in (subject(m, x) for x in ids) if t) or None
        facts = [about] if about and kind in ("need", "requirement", "timing") else []
        if kind == "need":
            label = ((needs.get(ids[0]) or {}).get("match") or {}).get("label")
            facts.append(
                "The evidence on how well the seller's product fits this need is disputed."
                if ids[0] in disputed
                else {"Partial": "The seller covers only part of this need, as far as is known.",
                      "Direct": "This is not confirmed as a priority yet."}.get(
                          label, "It is not known whether the seller covers this need.")
            )  # fmt: skip
        elif kind == "requirement":
            facts.append(
                "It is not clear whether the company requires this of its suppliers."
                if ids[0] in client_rejected
                else "The seller's documents do not settle whether it meets this supplier rule."
            )
        elif kind == "timing":
            facts.append("This has no confirmed date.")
        else:
            facts.append({
                "size": "The number of employees is not known.",
                "regulation": "It is not known which regulations apply.",
                "distress": "The company's financial health is not settled.",
                "no_timing": "No dated project, purchase or expansion is known.",
            }[kind])  # fmt: skip
        found = changes.get(ids[0]) if ids else changes.get(None)
        best = max(found, key=_RANK.get) if found else None
        rows.append({"kind": kind, "about": about, "outcome": best, "facts": facts,
                     "items": ids})  # fmt: skip
    if not rows:
        rows.append({"kind": "next", "about": None, "outcome": None,
                     "facts": ["Nothing is left open; the next step is a first conversation."]})  # fmt: skip
    return [{"id": f"Q{n}", **r} for n, r in enumerate(rows[:MAX_QUESTIONS], 1)]


# ── the code check on a drafted outreach (owner, 2026-12-26, live run f10b479e) ──
# The Outreach Strategist once returned a schema-valid reply whose strategy was "Test" and
# whose decision-maker list was empty. Code rejects such a draft, the strategist is asked
# once more, and if it fails again the run says outreach could not be generated.

NOT_GENERATED = "Outreach could not be generated"
_PLACEHOLDERS = {
    "test", "testing", "todo", "tbd", "placeholder", "lorem ipsum", "n/a", "na", "none",
    "null", "string", "example", "sample", "text", "...", "-", "x",
}  # fmt: skip
MIN_BODY_WORDS = 15
MIN_STRATEGY_WORDS = 5
# A greeting or title followed by a capitalised name: an invented named person. "Hi [first
# name]" and "Dear team" are fine.
_NAMED = re.compile(
    r"\b(?:Dear|Hi|Hello|Hey)\s+(?!Team\b|There\b|All\b|Everyone\b|Sir\b|Madam\b)"
    r"([A-Z][a-z]+)\b|\b(?:Mr|Mrs|Ms|Miss|Dr)\.?\s+[A-Z][a-z]+"
)


def _placeholder(value) -> bool:
    text = " ".join(str(value or "").split()).strip().casefold()
    return (
        not text
        or text.strip(".!?: ") in _PLACEHOLDERS
        or "lorem ipsum" in text
        or bool(re.fullmatch(r"<[^>]*>", text))
    )


# ── what the emails may say (owner, 2026-12-26, live run 3050f00f) ──
# Every statement about the seller comes from a verified service or held credential, and
# every statement about the prospect from a verified need, fact, requirement or timing
# signal. Each email names the ids it rests on; code rejects unknown ids, a disputed match
# used as a selling point, an offer of material the seller never mentions ("a brief case
# study") and guesses about the reader ("you have a busy pipeline"). Code does not check
# each sentence, so the note on a draft says exactly what was checked.

DRAFT_NOTE = (
    "DRAFT. Code checked only that each email names the verified items it rests on, and "
    "rejected unknown item ids, disputed matches used as selling points, offers of material "
    "the seller has not mentioned and guesses about the reader. It does not check each "
    "sentence. Review every sentence before sending."
)
_SELLING = ("Direct", "Partial")

# An offer: a verb of giving or showing, then within a few words a piece of material.
_OFFER = re.compile(
    r"\b(?:send|share|provide|offer|forward|attach|show you|walk you through|"
    r"take you through|run you through|set up|arrange|schedule|prepare|put together)\b"
    r"(?:\W+\w+){0,6}?\W+"
    r"(case[ -]stud(?:y|ies)|demo(?:nstration)?s?|decks?|white ?papers?|brochures?|"
    r"guides?|playbooks?|frameworks?|strateg(?:y|ies)|insights?|best practices|webinars?|"
    r"trials?|pilots?|samples?|one-pagers?|presentations?|resources?|materials?|"
    r"portfolios?|references?|benchmarks?|templates?|checklists?|roadmaps?)\b",
    re.IGNORECASE,
)
# A guess about what the reader thinks, feels or is doing.
_GUESS = re.compile(
    r"\byou(?:'ve| have)(?: got)? (?:a |an )?(?:busy|full|packed|hectic|lot on)\b|"
    r"\byou(?:'re| are) (?:busy|juggling|swamped|stretched|struggling|overwhelmed|"
    r"probably|likely|no doubt|surely|thinking|wondering|worried)\b|"
    r"\bI (?:imagine|bet|suspect|assume|know you|am sure you)\b|\bI'm sure you\b|"
    r"\bkeeps? you up\b|\bon your mind\b|\byou must be\b|\btop of mind\b|"
    r"\byour (?:busy|packed|full|hectic) (?:schedule|calendar|inbox|plate|week)\b|"
    r"\byou(?:'ve| have) (?:probably|likely|surely)\b",
    re.IGNORECASE,
)


def _stem(word: str) -> str:
    w = word.casefold().replace("-", " ")
    for end, to in (("ies", "y"), ("s", "")):
        if w.endswith(end) and not w.endswith("ss"):
            return w[: -len(end)] + to
    return w


def outreach_evidence(matrix: dict | None, disputed: set[str] | frozenset = frozenset()) -> dict:
    """The verified items an email may rest on, each with its id: the seller's services
    (S#) and held credentials (K#); the prospect's needs (N#, leaving out a need found by
    the Researcher that the cross-check did not confirm), facts (F#, numbered here),
    requirements (R#) and timing signals (timing:#). Plus the matches that may be used as
    selling points (undisputed Direct or Partial) and those that may not (disputed)."""
    m = matrix or {}
    disputed = set(disputed or ())

    def entry(i, text, quote):
        return {"id": i, "text": " ".join(str(text or "").split()), "quote": quote or ""}

    seller = [
        entry(x.get("id"), x.get("statement"), x.get("quote")) for x in m.get("services") or []
    ]
    seller += [
        entry(x.get("id"), x.get("statement"), x.get("quote"))
        for x in m.get("credentials") or []
        if x.get("kind") == "held"
    ]
    needs = [n for n in m.get("needs") or [] if not n.get("unconfirmed")]
    prospect = [entry(n.get("id"), n.get("statement"), n.get("quote")) for n in needs]
    prospect += [
        entry(f"F{i}", f"{f.get('kind')}: {f.get('value')}", f.get("quote"))
        for i, f in enumerate(m.get("facts") or [], 1)
    ]
    prospect += [
        entry(r.get("id"), r.get("statement"), r.get("quote")) for r in m.get("requirements") or []
    ]
    signals = (m.get("timing") or {}).get("signals") or []
    prospect += [
        entry(f"timing:{i}", f"{s.get('statement')} ({s.get('date') or 'undated'})", s.get("quote"))
        for i, s in enumerate(signals)
    ]
    selling, not_selling = [], []
    for n in needs:
        match = n.get("match") or {}
        if match.get("label") not in _SELLING or not match.get("service_id"):
            continue
        if n.get("id") in disputed:
            not_selling.append({"need": n["id"], "service": match["service_id"]})
        else:
            selling.append(
                {"need": n["id"], "service": match["service_id"], "label": match["label"]}
            )
    return {
        "seller": [x for x in seller if x["id"]],
        "prospect": [x for x in prospect if x["id"]],
        "selling_points": selling,
        "not_selling_points": not_selling,
    }


def _evidence_problems(role, email: dict, evidence: dict) -> list[str]:
    out = []
    known = {x["id"] for x in evidence["seller"] + evidence["prospect"]}
    ids = [str(i).strip() for i in email.get("based_on") or [] if str(i).strip()]
    if not ids:
        out.append(f"{role}: an email names no item ids it rests on (based_on)")
    unknown = [i for i in ids if i not in known]
    if unknown:
        out.append(f"{role}: unknown item id(s) {', '.join(unknown)}; use only EVIDENCE ids")
    for pair in evidence["not_selling_points"]:
        if pair["need"] in ids and pair["service"] in ids:
            out.append(
                f"{role}: uses the disputed match {pair['need']}-{pair['service']} as a "
                "selling point"
            )
    seller_text = " ".join(f"{x['text']} {x['quote']}" for x in evidence["seller"]).casefold()
    text = f"{email.get('subject') or ''}\n{email.get('body') or ''}"
    for m in _OFFER.finditer(text):
        if _stem(m.group(1)) not in seller_text:
            out.append(f"{role}: offers {m.group(0)!r}, which the seller has not mentioned")
    for m in _GUESS.finditer(text):
        out.append(f"{role}: guesses what the reader thinks or does ({m.group(0)!r})")
    return out


def outreach_problems(report: dict, evidence: dict | None = None) -> list[str]:
    """What makes a drafted outreach unusable; empty when it may be shown. Placeholder or
    empty text, no decision-maker, or an email too short or naming an invented person. With the run's
    evidence (outreach_evidence), also an email without item ids or with unknown ones, a
    disputed match used as a selling point, an unmentioned offer or a guess about the
    reader."""
    r = report or {}
    problems: list[str] = []
    strategy = r.get("outreach_strategy")
    if _placeholder(strategy) or len(str(strategy).split()) < MIN_STRATEGY_WORDS:
        problems.append(
            f"the outreach strategy is a placeholder or too short: {str(strategy)[:40]!r}"
        )
    makers = r.get("decision_makers") or []
    if not makers:
        problems.append("no decision-maker role is given")
    for dm in makers:
        role = dm.get("role_title")
        if _placeholder(role) or _placeholder(dm.get("role_rationale")):
            problems.append(
                f"a decision-maker's role or rationale is a placeholder: {str(role)[:40]!r}"
            )
        emails = dm.get("emails") or []
        if len(emails) != 3:
            problems.append(f"{role}: {len(emails)} email(s), not 3")
        for e in emails:
            body = str(e.get("body") or "")
            if _placeholder(e.get("subject")) or _placeholder(body):
                problems.append(f"{role}: an email subject or body is a placeholder")
            elif len(body.split()) < MIN_BODY_WORDS:
                problems.append(f"{role}: an email body is too short")
            for field in (body, e.get("subject"), role, dm.get("role_rationale")):
                if m := _NAMED.search(str(field or "")):
                    problems.append(f"names a named person ({m.group(0)!r}); address the role")
                    break
            if evidence is not None:
                problems.extend(_evidence_problems(role, e, evidence))
    return list(dict.fromkeys(problems))
