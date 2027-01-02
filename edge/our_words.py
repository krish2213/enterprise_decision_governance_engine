"""Small repairs of edge's own saved texts when they are shown (owner, 2027-01-02, decision
0023): the two companies go by their names, a finding reads as one clean line, and a news
quote is the headline or the sentence alone. Quoted text inside a line is never changed."""

from __future__ import annotations

import re

NAMES_RULE = (
    "Call the two companies by their names. Never write 'the principal', 'the client' or "
    "'the seller' for them.\n"
)

# "the client base" or "the principal reason" is ordinary English, not one of the two.
_ORDINARY = (
    r"(?![ -](?:base|list|portfolio|roster|side|facing|experience|relationship|reason|cause|"
    r"risk|concern|driver|challenge|market|office|focus|ingredient|product|activit|shareholder|"
    r"investor|executive|purpose|goal|aim|amount)s?)"
)
_SELLER = re.compile(
    rf"\b(?:the (?:principal|seller|selling)(?: company| firm)?|principal company)\b{_ORDINARY}",
    re.I,
)
_PROSPECT = re.compile(
    rf"\b(?:the client(?: company| firm| organi[sz]ation)?|client company)\b{_ORDINARY}", re.I
)
_QUOTED = re.compile(r"(\u201c[^\u201d]*\u201d|\"[^\"]*\")")


def possessive(name: str) -> str:
    """ "Jollibee\u2019s", "FlameX Foods\u2019"."""
    return f"{name}\u2019" + ("" if name.rstrip()[-1:].casefold() == "s" else "s")


def named(text: str | None, org: str, seller: str) -> str:
    """The text with both companies' names instead of their roles."""
    parts = _QUOTED.split(str(text or ""))
    for i in range(0, len(parts), 2):  # the odd ones are quotes
        t = re.sub(r",\s*the client,", "", parts[i], flags=re.I)
        for role, name in ((_SELLER, seller), (_PROSPECT, org)):
            if name:
                t = re.sub(rf"(?:{role.pattern})['\u2019]s\b",
                           lambda _m, n=name: possessive(n), t, flags=re.I)  # fmt: skip
                t = role.sub(lambda _m, n=name: n, t)
        parts[i] = t
    return "".join(parts)


_DOTTED = re.compile(r"\b(?:[A-Za-z]\.){2,}$")  # "U.S." keeps its last full stop


def finding(text: str | None, names: tuple[str, ...] = ()) -> str:
    """One finding as a line: a capital first, no full stop at the end and never ".,"."""
    t = " ".join(str(text or "").split()).replace(".,", ",").rstrip()
    if not _DOTTED.search(t):
        t = t.rstrip(" .,")
    if any(n and t.startswith(n) for n in names):  # a name keeps its own first letter
        return t
    return t[:1].upper() + t[1:]


_NEWS_TAIL = re.compile(
    r"\s*\|\s*(?:published\b|\d+ \w+ ago\b|(?:an?|one) \w+ ago\b|yesterday\b"
    r"|[A-Z][a-z]{2,8}\.? \d{1,2}, \d{4}\b|\d{1,2} [A-Z][a-z]{2,8}\.? \d{4}\b).*$",
    re.I | re.S,
)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.casefold()) if len(w) > 3}


def news_quote(quote: str | None, about: str = "") -> str | None:
    """A news result is stored as "headline | snippet | published <date> | <site>". Only the
    headline or the sentence is shown: the part closest to `about`, the statement it proves."""
    text = _NEWS_TAIL.sub("", str(quote or "")).strip(" |")
    parts = [p.strip() for p in text.split(" | ") if p.strip()]
    if not parts:
        return quote or None
    return max(parts, key=lambda p: len(_words(p) & _words(about)))  # the first one on a tie
