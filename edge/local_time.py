"""Dates and times as people read them, in the one zone EDGE_TIMEZONE sets (India). Stored
times stay in UTC."""

from __future__ import annotations

from datetime import datetime, timezone

from config import time_zone


def local(iso) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(time_zone())


def day(iso) -> str:
    """ "31 December 2026", or '' without a date."""
    d = local(iso)
    return f"{d.day} {d:%B %Y}" if d else ""


def day_time(iso) -> str:
    """ "31 December 2026, 09:05"."""
    d = local(iso)
    return f"{d.day} {d:%B %Y, %H:%M}" if d else ""
