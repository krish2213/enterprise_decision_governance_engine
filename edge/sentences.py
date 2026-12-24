"""Split source text into numbered sentences (decision 0012).

Agents see each source as "[1] ... [2] ..." and cite sentence numbers; code copies the
cited text from the stored source, so a quote can never be reworded. The numbering is
a pure function of the stored text, so it is the same every time it is recomputed.

The splitter is deliberately simple and deterministic. It does not need to be
linguistically perfect, only stable: a sentence it splits oddly is still cited and
copied exactly.
"""

from __future__ import annotations

import re

# A sentence ends at . ! or ? (optionally followed by closing quotes or brackets), then
# whitespace, then something that can start a sentence. Line breaks always end one.
_END = re.compile(r"[.!?][\"'\u2019\u201d)\]]*(?=\s+[\"'\u2018\u201c(\[]?[A-Z0-9])")
_LINE = re.compile(r"[^\r\n]+")
_LAST_WORD = re.compile(r"(\S+)$")

# Words that end in a full stop without ending the sentence ("Pvt. Ltd.", "Inc. is").
ABBREVIATIONS = frozenset(
    "mr mrs ms dr prof st jr sr vs etc e.g i.e no inc ltd pvt co corp plc llc"
    " u.s u.k u.a.e jan feb mar apr jun jul aug sep sept oct nov dec approx est".split()
)


def _is_abbreviation(text: str, dot: int) -> bool:
    m = _LAST_WORD.search(text, max(0, dot - 40), dot)
    if not m:
        return False
    word = m.group(1).lstrip("\"'(\u2018\u201c[").lower()
    return word in ABBREVIATIONS or (len(word) == 1 and word.isalpha())


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) offsets into `text` of each sentence, whitespace excluded."""
    spans: list[tuple[int, int]] = []
    for line in _LINE.finditer(text or ""):
        start = line.start()
        for m in _END.finditer(text, line.start(), line.end()):
            if text[m.start()] == "." and _is_abbreviation(text, m.start()):
                continue
            spans.append((start, m.end()))
            start = m.end()
        spans.append((start, line.end()))
    out = []
    for s, e in spans:
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if s < e:
            out.append((s, e))
    return out


# Keyword rules that flag sentences the agents must not miss (decision 0012). Simple and
# deterministic on purpose: a flag only draws attention, it never decides anything.
_UNITS = (
    r"employees|staff|people|workers|headcount|restaurants|stores|locations|outlets|sites"
    r"|branches|franchises|countries|markets|units|plants|factories"
)
FLAG_RULES: tuple[tuple[str, re.Pattern], ...] = (
    ("priority", re.compile(r"\bpriorit|\bstrateg|\bgoals?\b|\bobjectives?\b|\bfocus", re.I)),
    (
        "need",
        re.compile(
            r"\bneed|\brequire|\bmust\b|\bseek|\blooking for|\bchalleng|\bpain point"
            r"|\bproblem|\bstruggl|\bgaps?\b|\bshortage|\bimprov|\breduc|\baccelerat",
            re.I,
        ),
    ),
    (
        "size",
        re.compile(
            rf"\d[\d,.]*\+?\s*(?:{_UNITS})\b|\brevenue|\bturnover"
            r"|[$\u20ac\u00a3]\s?\d[\d,.]*\s*(?:million|billion|bn|m|b)?\b|\d\s*(?:million|billion)\b",
            re.I,
        ),
    ),
    (
        "compliance",
        re.compile(
            r"\bregulat|\bcomplian|\bcertif|\bISO\s?\d|\bFDA\b|\bGDPR\b|\bHIPAA\b|\bSOC\s?2"
            r"|\bhalal|\bkosher|\blicen[cs]|\baudit",
            re.I,
        ),
    ),
    (
        "timing",
        re.compile(
            r"\bQ[1-4]\b|\b(?:this|next) (?:year|quarter|month)|\bwithin \d+|\bdeadline"
            r"|\btender|\bRFP\b|\bRFQ\b|\blaunch|\broll ?out|\bupcoming|\bby (?:the )?end of",
            re.I,
        ),
    ),
)


def sentence_flags(sentence: str) -> list[str]:
    """Names of the flag rules that match, in a fixed order."""
    return [name for name, rule in FLAG_RULES if rule.search(sentence)]


def number_sentences(text: str) -> str:
    """The text as the agents see it: one "[n] sentence" per line, numbered from 1, with
    any flags in brackets before the sentence ("[4] (priority, need) ...")."""
    lines = []
    for i, (s, e) in enumerate(sentence_spans(text), 1):
        flags = sentence_flags(text[s:e])
        label = f"({', '.join(flags)}) " if flags else ""
        lines.append(f"[{i}] {label}{text[s:e]}")
    return "\n".join(lines)
