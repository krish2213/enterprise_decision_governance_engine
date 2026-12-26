"""First-call questions (decision 0012, E3): the open items the Outreach Strategist turns
into questions for the first call, and the code check on its answer. Pure code."""

from __future__ import annotations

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
