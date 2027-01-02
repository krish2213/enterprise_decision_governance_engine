"""The plain first-call questions and what each answer shows, in words made by code: used
when the writers fail. The subject goes inside the sentence in the grammar it was saved in
(a thing, an action or a rule for suppliers); one that fits none of these is quoted."""

from __future__ import annotations

import re

# Actions a need or a sign may start with. Words that are as often a thing (design, support,
# supply) are left out: "your plan for design support" reads well, "planning to design" not.
_VERBS = frozenset(
    "achieve accelerate acquire add adopt automate avoid boost bring build centralise "
    "centralize choose close consolidate create cut deliver develop digitise digitize "
    "diversify double eliminate enable enhance enter ensure establish expand extend find fix "
    "get grow hire implement improve increase install integrate introduce invest keep launch "
    "lower maintain meet migrate minimise minimize modernise modernize move obtain open "
    "optimise optimize protect provide raise reach recruit reduce relocate renovate replace "
    "restructure roll scale secure select serve simplify standardise standardize start "
    "streamline strengthen switch transform upgrade".split()
)
_WANTS = re.compile(
    r"(?:(?:still |also |currently )?(?:wants?|needs?|plans?|aims?|intends?|seeks?|hopes?)|"
    r"(?:is|are) (?:planning|looking|aiming|seeking|going))\b(?: (to|for))?\s+",
    re.I,
)
_MUST = re.compile(
    r"(?:all |any |its |their |your |the |an? )?(?:suppliers?|vendors?|partners?)\s+"
    r"(?:must|shall|should|(?:is|are) required to|needs? to|ha(?:s|ve) to)\s+(?!not\b|never\b)",
    re.I,
)
_SENTENCE = re.compile(
    r"\b(?:is|are|was|were|has|have|had|will|must|shall|should|can|may|wants?|needs to|plans to)\b",
    re.I,
)
_ROLES = r"(?:the )?(?:client|company|prospect)"

_BARE = {
    "need": "Which priority matters most to you this year?",
    "requirement": "What do you need to see from a new supplier?",
    "timing": "When does your next project start?",
    "size": "How many people work at your company?",
    "regulation": "Which regulations must your suppliers help you meet?",
    "distress": "How are budgets for new suppliers looking this year?",
    "no_need": "What are your main priorities for the next 12 months?",
    "no_timing": "Is a project or purchase planned for the coming months?",
    "next": "Who decides on new suppliers, and what would the next step be?",
}
_SHOWS = {
    "need": "Shows how much this matters and whether you can serve it",
    "requirement": "Shows what you must prove to become a supplier",
    "timing": "Shows whether there is a real project to sell into",
    "size": "Shows whether the company is large enough for you",
    "regulation": "Shows which regulations you would have to support",
    "distress": "Shows whether there is money for a new supplier",
    "no_need": "Gives you a first need to match your products against",
    "no_timing": "Shows whether this is the right time to sell",
    "next": "Shows who to speak to and what to prepare",
}
# A second question of the same kind names its subject, so no line is shown twice.
_SHOWS_ABOUT = {
    "need": "Shows whether you can serve \u201c{}\u201d",
    "requirement": "Shows whether you can meet \u201c{}\u201d",
    "timing": "Shows whether \u201c{}\u201d is a current plan",
}
_OTHER = "Fills a gap in the evidence"


def _tidy(text) -> str:
    return " ".join(str(text or "").split()).strip(" .?;:,")


def _lower(text: str, quote: str = "") -> str:
    """The first letter small, unless the first word is a code, an abbreviation or a name:
    a word the source writes with a capital inside a sentence."""
    word = text.split(" ", 1)[0]
    plain = word[1:] == word[1:].lower() and not any(ch.isdigit() for ch in word)
    inside = re.search(rf"[a-z,] {re.escape(word)}\b", quote)
    headline = not re.search(r" [a-z]{5,}", quote)  # Every Word Has A Capital
    return text[:1].lower() + text[1:] if plain and (headline or not inside) else text


def _yours(text: str) -> str:
    return re.sub(r"\b(?:its|their)\b", "your", text)


def _base(word: str) -> str | None:
    """The action behind "opens", "opening" or "opened", or None."""
    w = word.casefold()
    for end in ("", "s", "es", "ing", "ed", "d"):
        stem = w[: len(w) - len(end)]
        if w.endswith(end):
            for verb in (stem, stem + "e", stem[:-1]):
                if verb in _VERBS and (verb != stem[:-1] or stem[-1:] == stem[-2:-1]):
                    return verb
    return None


def _parts(text: str, org: str) -> tuple[str, str, str]:
    """(first word, the rest, the whole), without the company's name and words for wanting."""
    who = rf"(?:{re.escape(_tidy(org))}|{_ROLES})" if _tidy(org) else _ROLES
    t = re.sub(rf"^{who}(?:['\u2019]s?)?\s+(?=\S)", "", text, flags=re.I)
    t = _WANTS.sub("", t, count=1) if _WANTS.match(t) else t
    t = re.sub(r"^(?:is|are)\s+(?=\w+ing\b)", "", t, flags=re.I)
    first, _, rest = t.partition(" ")
    return first, _yours(rest), _yours(t)


def _need(text: str, org: str, quote: str) -> str:
    first, rest, whole = _parts(text, org)
    if first.casefold() in _VERBS and rest:
        return f"How are you planning to {first.casefold()} {rest}?"
    if _SENTENCE.search(whole):
        return f"How does \u201c{text}\u201d affect your plans this year?"
    return f"What is your plan for {_lower(whole, quote)}?"


def _requirement(text: str, org: str, quote: str) -> str:
    first, rest, whole = _parts(text, org)
    if m := _MUST.match(whole):
        return f"Do your suppliers have to {whole[m.end() :]}, and what proof do you need?"
    if first.casefold() in _VERBS and rest:
        return f"Do your suppliers have to {first.casefold()} {rest}, and what proof do you need?"
    if _SENTENCE.search(whole) or re.match(r"(?:suppliers?|vendors?|partners?)\b", whole, re.I):
        return f"How do you apply the rule \u201c{text}\u201d to new suppliers?"
    return f"What do you need to see from suppliers on {_lower(whole, quote)}?"


def _timing(text: str, org: str, quote: str) -> str:
    first, rest, whole = _parts(text, org)
    verb = _base(first)
    if verb and rest:
        if first.casefold().endswith("ed"):
            return f"When did you {verb} {rest}, and what comes next?"
        return f"When do you plan to {verb} {rest}?"
    if _SENTENCE.search(whole) or re.search(r"(?<!-)\b\w+ed\b(?!-)", whole):
        return f"What comes next after \u201c{text}\u201d, and when?"
    thing = re.sub(r"^(?:an?|the|your)\s+", "", whole, flags=re.I)
    return f"What is the timing of your {_lower(thing, quote)}?"


def question(kind: str, about: str | None, org: str, quote: str | None = None) -> str:
    """One question to ask; without a subject, one that needs none. `quote` only tells
    whether the subject starts with a name."""
    text = _tidy(str(about or "").split("; ")[0])
    make = {"need": _need, "requirement": _requirement, "timing": _timing}.get(kind)
    return make(text, org, str(quote or "")) if make and text else _BARE[kind]


def add_meanings(rows: list[dict]) -> list[dict]:
    """Each row with its `meaning`, by its `kind` (None: unknown) and `subject`. No two rows
    show the same line: a repeated kind names its subject, and a line still shown is null."""
    used: set[str] = set()
    out = []
    for r in rows:
        kind, subject = r.get("kind"), _tidy(r.get("subject"))
        line = _SHOWS.get(kind, _OTHER)
        if line in used and subject and kind in _SHOWS_ABOUT:
            line = _SHOWS_ABOUT[kind].format(subject)
        shown = None if line in used else line
        used.add(line)
        better = r.get("outcome")
        if shown:
            shown += f", and could change the result to {better.capitalize()}." if better else "."
        out.append({k: v for k, v in r.items() if k not in ("kind", "subject")} | {"meaning": shown})  # fmt: skip
    return out
