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
