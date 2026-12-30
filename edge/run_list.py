"""Paging for the runs list: prospects, filters, search, and one prospect's runs.

Pure functions over run heads (run_id, org_name, status, created_at; newest first), so
no run is ever cut off by a fixed limit: every prospect and every run is reachable by
paging. The caller passes only the runs the viewer may see (visitors: public samples),
so every count and total here is already the viewer's own.
"""

from __future__ import annotations

from edge.repository import ACTIVE_STATUSES

PROSPECT_PAGE = 10
RUN_PAGE = 20
MAX_PAGE = 100
EARLIER_SHOWN = 2  # earlier runs shown under each prospect
# Below this many prospects the page shows no search or filters, so "default" is "all":
# nothing may hide behind a filter the page does not offer.
CONTROLS_MIN = 6

WAITING = frozenset({"awaiting_approval"})
DECIDED = frozenset({"approved", "completed", "rejected"})
FILTERS = ("waiting", "decided", "all", "default")


def prospect_key(name: str | None) -> str:
    """One prospect per company name, whatever its case or outer spaces."""
    return str(name or "").strip().lower()


def matches(name: str | None, q: str) -> bool:
    q = prospect_key(q)
    return not q or q in prospect_key(name)


def page_args(args, default: int) -> tuple[int, int]:
    """(offset, limit) from request args, clamped; bad values fall back to defaults."""

    def num(key: str, fallback: int) -> int:
        try:
            return int(args.get(key, fallback))
        except (TypeError, ValueError):
            return fallback

    return max(0, num("offset", 0)), min(MAX_PAGE, max(1, num("limit", default)))


def group(heads: list[dict]) -> list[dict]:
    """Prospects, newest latest run first. Each: key, name (as its latest run spells
    it), status of the latest run, and every run id, newest first."""
    out: dict[str, dict] = {}
    for h in heads:
        key = prospect_key(h["org_name"])
        p = out.get(key)
        if p is None:
            out[key] = {
                "key": key,
                "name": h["org_name"],
                "status": h["status"],
                "run_ids": [h["run_id"]],
            }
        else:
            p["run_ids"].append(h["run_id"])
    return list(out.values())


def kind(status: str) -> str:
    if status in WAITING:
        return "waiting"
    if status in DECIDED:
        return "decided"
    if status in ACTIVE_STATUSES:
        return "running"
    return "other"  # failed, or anything older


def _counts(prospects: list[dict]) -> dict:
    return {
        "waiting": sum(kind(p["status"]) == "waiting" for p in prospects),
        "decided": sum(kind(p["status"]) == "decided" for p in prospects),
        "all": len(prospects),
    }


def page_prospects(heads: list[dict], q: str, filt: str, offset: int, limit: int) -> dict:
    """One page of prospects for a search and filter.

    Counts are per filter within the search; `overall` counts ignore the search.
    "default" is "waiting" when any prospect is waiting (in the search) and there are
    at least CONTROLS_MIN prospects in all, else "all".
    "All" lists every prospect, a running one first. Under "waiting" or "decided" a
    running prospect is still pinned to the top of the first page (it is not counted in
    that filter's total)."""
    prospects = group(heads)
    found = [p for p in prospects if matches(p["name"], q)]
    counts = _counts(found)
    if filt == "default":
        many = len(prospects) >= CONTROLS_MIN
        filt = "waiting" if counts["waiting"] and many else "all"
    running = [p for p in found if kind(p["status"]) == "running"]
    if filt == "all":
        chosen = running + [p for p in found if kind(p["status"]) != "running"]
        pinned = []
    else:
        chosen = [p for p in found if kind(p["status"]) == filt]
        pinned = running if offset == 0 else []
    page = chosen[offset : offset + limit]
    end = offset + len(page)
    return {
        "filter": filt,
        "pinned": pinned,
        "page": page,
        "counts": counts,
        "overall": _counts(prospects),
        "total": len(chosen),
        "next_offset": end if end < len(chosen) else None,
    }


def page_runs(heads: list[dict], offset: int, limit: int) -> dict:
    """One page of runs (already filtered), newest first."""
    page = heads[offset : offset + limit]
    end = offset + len(page)
    return {
        "page": page,
        "total": len(heads),
        "next_offset": end if end < len(heads) else None,
    }
