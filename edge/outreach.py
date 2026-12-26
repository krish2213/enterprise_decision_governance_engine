"""First-call questions (decision 0012, E3): the open items the Outreach Strategist turns
into questions for the first call, and the code check on its answer. Pure code."""

from __future__ import annotations

import re

MAX_QUESTIONS = 5


def open_items(outcome: dict) -> list[dict]:
    """The outcome's open items, numbered Q1..Qn: first what could change the outcome,
    then the other gaps, each naming what it is about (failed verification is about EDGE's evidence, not the client,
    so it is left out)."""
    texts: list[str] = [
        c["text"] + (f" ({c['item']}: {c['subject']})" if c.get("subject") else "")
        for c in outcome.get("could_change") or []
        if c.get("text")
    ]
    texts += [
        g["text"]
        for g in outcome.get("gaps") or []
        if g.get("text") and g.get("kind") != "verification"
    ]
    seen, items = set(), []
    for text in texts:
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
