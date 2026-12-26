"""Calendar dates for news items. Serper gives news dates as text, often relative
("3 days ago"); an agent cannot turn that into a date, so code does it, against the time
the result was fetched (cached results keep their fetch time). Deterministic."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

_RELATIVE = re.compile(r"^(\d+)\s*(min|minute|hour|day|week|month|year)s?\s+ago$", re.I)
_FORMATS = ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%Y-%m-%d")


def _months_back(day: date, months: int) -> str:
    total = day.year * 12 + day.month - 1 - months
    y, m = divmod(total, 12)
    return f"{y:04d}-{m + 1:02d}"


def news_date(raw: str | None, fetched: date) -> str | None:
    """YYYY-MM-DD, or YYYY-MM / YYYY when the text is only that precise; None if unreadable."""
    text = " ".join(str(raw or "").split())
    if not text:
        return None
    if m := _RELATIVE.match(text):
        n, unit = int(m[1]), m[2].lower()
        if unit in ("min", "minute", "hour"):
            return fetched.isoformat()
        if unit in ("day", "week"):
            return (fetched - timedelta(days=n * (7 if unit == "week" else 1))).isoformat()
        if unit == "month":
            return _months_back(fetched, n)
        return str(fetched.year - n)
    for fmt in _FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


# ── dates written in text (the Researcher's checks, decision 0014) ──────────

_MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_ORD = r"(?:st|nd|rd|th)?"
# Most precise first, so "5 March 2021" is one day, not "March 2021".
_DATE = re.compile(
    r"\b(?:"
    r"(?P<iy>\d{4})-(?P<im>\d{2})-(?P<id>\d{2})"
    rf"|(?P<d1>\d{{1,2}}){_ORD}\s+(?P<m1>{_MONTH})\.?,?\s+(?P<y1>\d{{4}})"
    rf"|(?P<m2>{_MONTH})\.?\s+(?P<d2>\d{{1,2}}){_ORD},?\s+(?P<y2>\d{{4}})"
    rf"|(?P<m3>{_MONTH})\.?,?\s+(?P<y3>\d{{4}})"
    r"|(?P<my>\d{4})-(?P<mm>\d{2})(?!-?\d)"
    r")\b",
    re.I,
)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def _month(name: str) -> int:
    return _MONTHS.index(name[:3].lower()) + 1


def _from_match(m: re.Match) -> str | None:
    g = m.groupdict()
    try:
        if g["iy"]:
            return date(int(g["iy"]), int(g["im"]), int(g["id"])).isoformat()
        if g["d1"]:
            return date(int(g["y1"]), _month(g["m1"]), int(g["d1"])).isoformat()
        if g["d2"]:
            return date(int(g["y2"]), _month(g["m2"]), int(g["d2"])).isoformat()
        if g["m3"]:
            return f"{int(g['y3']):04d}-{_month(g['m3']):02d}"
        if g["my"] and 1 <= int(g["mm"]) <= 12:
            return f"{int(g['my']):04d}-{int(g['mm']):02d}"
    except ValueError:
        return None
    return None


def dates_in(text: str) -> list[str]:
    """Every calendar date written in the text, as YYYY-MM-DD (a day) or YYYY-MM (a month
    only), in order: "5 March 2021", "Nov 2, 2026", "March 2021", "2026-11-02"..."""
    return [d for m in _DATE.finditer(str(text or "")) if (d := _from_match(m))]


def normal_date(text: str) -> str | None:
    """One date written in any of those formats, normalised; None if it is not one."""
    m = _DATE.fullmatch(" ".join(str(text or "").split()).rstrip("."))
    return _from_match(m) if m else None
