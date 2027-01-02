"""Paging for the runs list: prospects, filters, search, and one prospect's runs.

Pure functions over run heads (run_id, org_name, principal_name, status, created_at;
newest first), so
no run is ever cut off by a fixed limit: every prospect and every run is reachable by
paging. The caller passes only the runs the viewer may see (visitors: public samples),
so every count and total here is already the viewer's own.
"""

from __future__ import annotations

from edge.repository import ACTIVE_STATUSES

PROSPECT_PAGE = 10
RUN_PAGE = 20
MAX_PAGE = 100
# Below this many prospects the page shows no search or filters, so "default" is "all":
# nothing may hide behind a filter the page does not offer.
CONTROLS_MIN = 6

WAITING = frozenset({"awaiting_approval"})
DECIDED = frozenset({"approved", "completed", "rejected"})
STOPPED = "stopped"
FILTERS = ("waiting", "decided", "all", "default")


def _norm(name: str | None) -> str:
    return " ".join(str(name or "").split()).casefold()


def prospect_key(name: str | None, seller: str | None) -> str:
    """One prospect per prospect name and selling company, whatever their case or extra
    spaces. Different spellings are never merged. Names hold no line breaks."""
    return f"{_norm(name)}\n{_norm(seller)}"


def matches(q: str, *names: str | None) -> bool:
    """Whether any of the names contains the search."""
    q = _norm(q)
    return not q or any(q in _norm(n) for n in names)


def page_args(args, default: int) -> tuple[int, int]:
    """(offset, limit) from request args, clamped; bad values fall back to defaults."""

    def num(key: str, fallback: int) -> int:
        try:
            return int(args.get(key, fallback))
        except (TypeError, ValueError):
            return fallback

    return max(0, num("offset", 0)), min(MAX_PAGE, max(1, num("limit", default)))


def kind(status: str) -> str:
    if status in WAITING:
        return "waiting"
    if status in DECIDED:
        return "decided"
    if status in ACTIVE_STATUSES:
        return "running"
    if status == STOPPED:
        return "stopped"
    return "failed"


def listed(heads: list[dict]) -> list[dict]:
    """Without the analyses a person stopped: those are only in the audit log."""
    return [h for h in heads if kind(h["status"]) != "stopped"]


def latest_finished(heads: list[dict]) -> dict | None:
    """The newest analysis that reached a result. A running or failed one never is."""
    return next((h for h in heads if kind(h["status"]) in ("waiting", "decided")), None)


def group(heads: list[dict]) -> list[dict]:
    """Prospects, the one with the newest analysis first. Each: key, name and seller (as
    its latest finished analysis spells them), `latest` (that analysis, or None), `newer`
    (the newest analysis when it is running or failed and newer than `latest`, or None),
    `kind` (waiting, decided or none: from `latest` only) and `run_count`."""
    found: dict[str, list[dict]] = {}
    for h in listed(heads):
        found.setdefault(prospect_key(h["org_name"], h["principal_name"]), []).append(h)
    out = []
    for key, mine in found.items():
        latest = latest_finished(mine)
        shown = latest or mine[0]
        out.append(
            {
                "key": key,
                "name": shown["org_name"],
                "seller": shown["principal_name"] or None,
                "latest": latest,
                "newer": mine[0] if mine[0] is not latest else None,
                "kind": kind(latest["status"]) if latest else "none",
                "run_count": len(mine),
            }
        )
    return out


def _counts(prospects: list[dict]) -> dict:
    return {
        "waiting": sum(p["kind"] == "waiting" for p in prospects),
        "decided": sum(p["kind"] == "decided" for p in prospects),
        "all": len(prospects),
    }


def page_prospects(heads: list[dict], q: str, filt: str, offset: int, limit: int) -> dict:
    """One page of prospects for a search (prospect or selling company) and filter.

    Counts are per filter within the search; `overall` counts ignore the search.
    "default" is "waiting" when any prospect is waiting (in the search) and there are
    at least CONTROLS_MIN prospects in all, else "all".
    "All" lists every prospect, one with a running analysis first. Under "waiting" or
    "decided" a prospect with a running analysis that is not in the filter is still pinned
    to the top of the first page (it is not counted in that filter's total)."""
    prospects = group(heads)
    found = [p for p in prospects if matches(q, p["name"], p["seller"])]
    counts = _counts(found)
    if filt == "default":
        many = len(prospects) >= CONTROLS_MIN
        filt = "waiting" if counts["waiting"] and many else "all"

    def is_running(p: dict) -> bool:
        return bool(p["newer"]) and kind(p["newer"]["status"]) == "running"

    if filt == "all":
        chosen = sorted(found, key=lambda p: not is_running(p))  # stable: newest first
        pinned = []
    else:
        chosen = [p for p in found if p["kind"] == filt]
        pinned = [p for p in found if is_running(p) and p["kind"] != filt] if offset == 0 else []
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
    """One page of runs (already filtered and sorted)."""
    page = heads[offset : offset + limit]
    end = offset + len(page)
    return {
        "page": page,
        "total": len(heads),
        "next_offset": end if end < len(heads) else None,
    }
