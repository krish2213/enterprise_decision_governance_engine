"""What may be read by a client (owner, 2027-01-02, decision 0022): the lead record and the
PDF never say how edge works. Saved texts are checked sentence by sentence: only the sentence
that says it is left out. Quotes and a person's own words are never checked here."""

from __future__ import annotations

import re

_NUM = r"(?:\d+|no|one|two|three|four|five|six|seven|eight|nine|ten|several)"
# What edge's AI did, in the past or as "could not": "AI agents check stock" is a business.
_DID = (
    r"(?:(?:(?:has|have|had)\s+)?(?:not\s+|also\s+|only\s+)?"
    r"(?:found|confirmed|rejected|checked|judged|reviewed|verified|flagged|scored|concluded"
    r"|(?:dis)?agreed|analy[sz]ed|searched|read|decided)"
    r"|(?:did|could|can)(?:\s+not|n['\u2019]t)\s+(?:find|confirm|check|verify|agree|decide))\b"
)
_BY = r"(?:found|confirmed|rejected|judged|verified|disputed)"
_READ = r"(?:read|searched|checked|fetched)"
_PAGES = r"(?:(?:web|news|public|search)\s+)*(?:topics?|pages?|sites?|sources?|results?|articles?|files?)"
# Edge's own AI, steps, rules, codes and searches: never in a text a client reads. An AI, a
# model or an agent counts only when it does edge's work ("the model confirmed"); the same
# words in a company's own business stay.
_HOW = re.compile(
    r"\b(?i:quality assurance|cross-?\s?check\w*|deal-?breaker checks?|run id)\b"
    r"|\b(?i:second (?:AI |language )?model)\b(?! (?:store|shop|plant|factory|line|year))"
    r"|(?i:\bedge['\u2019]s (?:AI|agents?|models?)\b)"
    rf"|\b(?i:(?:the|an?|our|edge|another|{_NUM})\s+(?:(?:AI|edge|review|language)\s+)?"
    rf"(?:AI|LLMs?|models?|agents?|researcher)\s+{_DID})"
    rf"|\b(?i:(?:AI|edge|review) (?:agents?|models?)\s+{_DID})"
    rf"|\b(?i:(?:edge|Gemini|Groq)\s+{_DID})"
    rf"|\b(?i:{_BY}\s+by\s+(?:(?:an?|the|our|another|edge['\u2019]s)\s+)?(?:AI|LLM|Gemini|Groq"
    r"|language model|model|researcher|(?:AI |review )?agents?))\b(?! of\b)"
    r"|\b(?i:this (?:analysis|report|note) (?:was|is) (?:made|written|generated|produced|checked)"
    r" (?:by|with|using))\b"
    r"|\b[Tt]he (?:Company Analyst|Client Collector|Client Synthesizer|Scorer|Advocate|Skeptic"
    r"|Researcher|Auditor|Reporter|Arbiter|Outreach Strategist)\b"
    r"|(?<![A-Z]{2} )(?<!upplier )\b[Rr]ule [1-6]\b(?! of\b)"
    r"|\b(?i:the rules? (?:gave|fired|decided))\b|\b(?i:rubric v?\d)"
    r"|\brun [0-9a-f]{8,}\b"
    rf"|\b(?i:{_NUM} (?:(?:web|news|page|online)\s+)*(?:search(?:es)?|web topics?))\b"
    rf"|\b(?i:{_READ} (?:only )?{_NUM} {_PAGES})\b"
    rf"|\b(?i:{_NUM} {_PAGES} (?:was|were) {_READ})\b"
    rf"|\b(?i:{_NUM} (?:of (?:the )?\d+ )?claims? (?:was |were )?(?:confirmed|checked|rejected))\b"
)
# An item's code, such as N1 or timing:0. A name such as S3 may also be a product, so it
# stays when the saved facts use it.
_CODE = re.compile(r"\b(?:[NRSKF]\d{1,2}|timing:\d+)\b")

_END = re.compile(r"[.!?][\"'\u201d\u2019)\]]*\s+")
_SHORT = re.compile(
    r"(?:\b(?:[A-Za-z]\.)+|\b(?:Inc|Ltd|Co|Corp|Mr|Mrs|Ms|Dr|St|No|vs|approx|etc|Pvt|Jr|Sr)\.)$"
)
_STARTS = re.compile(
    r"(?:The|It|Its|This|That|These|They|Their|A|An|In|On|At|No|One|Our|We|But|And|However)\b"
)


def _sentences(text: str) -> list[str]:
    """The sentences of one paragraph. A short form such as "U.S." or "Inc." ends one only
    when the next word clearly starts another."""
    out, start = [], 0
    for m in _END.finditer(text):
        rest = text[m.end() :]
        if rest[:1].islower():
            continue
        if _SHORT.search(text[start : m.start() + 1]) and not _STARTS.match(rest):
            continue
        out.append(text[start : m.end()].strip())
        start = m.end()
    return [s for s in (*out, text[start:].strip()) if s]


def client_safe(text: str | None, known: str = "") -> bool:
    """Whether nothing in the text says how edge works. `known`: the analysis's own facts and
    quotes, in one text."""
    text = str(text or "")
    if _HOW.search(text):
        return False
    return all(re.search(rf"\b{re.escape(m[0])}\b", known) for m in _CODE.finditer(text))


def client_text(text: str | None, known: str = "") -> str:
    """The text without the sentences that say how edge works; "" when none is left. The
    paragraphs stay."""
    paragraphs = (
        " ".join(s for s in _sentences(" ".join(p.split())) if client_safe(s, known))
        for p in re.split(r"\n\s*\n", str(text or ""))
    )
    return "\n\n".join(p for p in paragraphs if p)
