"""First-call questions (decision 0012, E3): the open items the Outreach Strategist turns
into questions for the first call, and the code check on its answer. Pure code."""

from __future__ import annotations

import re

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


def open_items(
    outcome: dict, matrix: dict | None = None, client_rejected: set[str] | frozenset = frozenset()
) -> list[dict]:
    """The outcome's open items, numbered Q1..Qn, in the order they block it (owner,
    2026-12-26): first the items behind the rule that fired, then what could change the
    outcome, then the other gaps. Each names what it is about; one item per subject.
    Failed verification is about EDGE's evidence, not the client, so it is left out."""
    o = outcome or {}
    blocks = _blocker(o, matrix)
    ranked: list[tuple[int, str]] = []
    used: set[str] = set()
    for ids, text in _requirement_items(o, matrix, set(client_rejected)):
        ranked.append((0 if any(blocks("requirement", i) for i in ids) else 2, text))
        used.update(ids)
    for c in o.get("could_change") or []:
        item = c.get("item")
        if not c.get("text") or (item and item in used):
            continue
        text = c["text"] + (f" ({item}: {c['subject']})" if c.get("subject") else "")
        ranked.append((0 if blocks(c.get("kind"), item) else 1, text))
        if item:
            used.add(item)
    for g in o.get("gaps") or []:
        item = g.get("id")
        if not g.get("text") or g.get("kind") == "verification" or (item and item in used):
            continue
        ranked.append((0 if blocks(g.get("kind"), item) else 2, g["text"]))
        if item:
            used.add(item)
    seen, items = set(), []
    for _, text in sorted(ranked, key=lambda x: x[0]):
        if text not in seen:
            seen.add(text)
            items.append({"id": f"Q{len(items) + 1}", "text": text})
    return items


def keep_questions(questions: list[dict], items: list[dict]) -> tuple[list[dict], int]:
    """The questions that point at a listed open item, one per item, at most
    MAX_QUESTIONS, each with the item's text beside it; and how many were dropped."""
    texts = {i["id"]: i["text"] for i in items}
    kept, used = [], set()
    for q in questions or []:
        about = str(q.get("about") or "").strip().upper()
        question = " ".join(str(q.get("question") or "").split())
        if about in texts and about not in used and question and len(kept) < MAX_QUESTIONS:
            used.add(about)
            kept.append({"about": about, "open_item": texts[about], "question": question})
    return kept, len(questions or []) - len(kept)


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


def outreach_problems(report: dict, items: list[dict]) -> list[str]:
    """What makes a drafted outreach unusable; empty when it may be shown. Placeholder or
    empty text, no decision-maker, an email too short or naming an invented person, or
    open items without a single first-call question about one of them."""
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
    if items:
        kept, _ = keep_questions(r.get("first_call_questions") or [], items)
        if not kept:
            problems.append("no first-call question about any listed open item")
    return list(dict.fromkeys(problems))
