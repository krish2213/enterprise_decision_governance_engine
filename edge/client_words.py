"""What may be read by a client (owner, 2027-01-02, decision 0022): the lead record and the
PDF never say how edge works. Quotes and a person's own words are never checked here."""

from __future__ import annotations

import re

# How an analysis is made: never in a text a client reads.
_HOW = re.compile(
    r"quality assurance|cross-?\s?check|(?:second|language) model|\bLLMs?\b|\bGemini\b|\bGroq\b"
    r"|\b(?:AI|edge(?:['\u2019]s)?|review) agents?\b|deal-?breaker|\brubric\b|\brun id\b"
    r"|\bthe rules?\b(?= (?:gave|fired|decided))|\b(?:rule|step) \d|\barbiter\b"
    r"|\bthe (?:company analyst|client collector|client synthesizer|scorer|advocate|skeptic"
    r"|researcher|auditor|reporter|outreach strategist)\b"
    r"|\b(?:\d+|no|one|two|three|four|five) (?:web|news) (?:topics?|items?|results?|searche?s?)\b"
    r"|\b(?:\d+|no) (?:searche?s?|pages?|files?|documents?|sources?|claims?)\b"
    r"|\b(?:[NRSKF]\d{1,2}|timing:\d+)\b",
    re.I,
)
# Words that may also be the two companies' own business, such as an AI product or an
# estate agent: allowed only when the saved facts use them.
_TOPIC = re.compile(r"\b(AI|artificial intelligence|models?|agents?)\b", re.I)


def client_safe(text: str | None, known: str = "") -> bool:
    """Whether a text edge wrote can be shown to a client. `known`: the analysis's own facts
    and quotes, in one text."""
    text = str(text or "")
    if _HOW.search(text):
        return False
    return all(re.search(rf"\b{re.escape(m[0])}\b", known, re.I) for m in _TOPIC.finditer(text))
