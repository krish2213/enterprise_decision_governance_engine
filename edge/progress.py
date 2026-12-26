"""A run's progress for the UI to poll (owner, 2026-12-26): the fixed stages with their
status and times, each agent's first start, the current tool and short real findings.
Built from the run's timeline, steps and a few small artifacts; never from the sources
or the evidence, so it stays cheap to call every few seconds. Pure code."""

from __future__ import annotations

from datetime import datetime

# (key, label for the UI, the stage name main.py writes in the timeline), in run order.
PROGRESS_STAGES: tuple[tuple[str, str, str], ...] = (
    ("company_context", "Company context", "Company Context Extraction"),
    ("client_collection", "Client data collection", "Client Data Collection"),
    ("client_synthesis", "Client context synthesis", "Client Context Synthesis"),
    ("need_matching", "Need matching", "Need Matching"),
    ("review", "Review", "Review"),
    ("cross_check", "Cross-check", "Cross-check"),
    ("research", "Research", "Research"),
    ("report", "Approver note and report", "Approver Note and Report"),
    ("outreach", "Outreach drafting", "Outreach Drafting"),
)
_SEP = " — "
_ENDS = {"complete": "done", "completed": "done", "failed": "failed", "skipped": "skipped"}
MAX_FINDING = 160


def _when(ts: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(ts) if ts else None
    except ValueError:
        return None


def _seconds(start: str | None, end: datetime | None) -> float | None:
    a = _when(start)
    return round((end - a).total_seconds(), 1) if a and end else None


def stages(timeline: list[dict], active: bool, now: datetime) -> list[dict]:
    """Each fixed stage: pending (not reached, run active), running, done, failed,
    skipped, or not_run (never reached and the run has stopped). A stage started and
    never ended is failed once the run has stopped."""
    events: dict[str, list[tuple[str, str]]] = {}
    for entry in timeline or []:
        name, _, word = str(entry.get("stage") or "").partition(_SEP)
        events.setdefault(name.strip(), []).append((word.strip(), entry.get("timestamp")))
    out = []
    for key, label, name in PROGRESS_STAGES:
        seen = events.get(name) or []
        starts = [i for i, (w, _) in enumerate(seen) if w.lower().startswith("started")]
        after = seen[starts[-1] + 1 :] if starts else seen
        ends = [(w, t) for w, t in after if w.split(" ")[0].lower() in _ENDS]
        started_at = seen[starts[-1]][1] if starts else None
        if ends:
            word, ended = ends[-1]
            status = _ENDS[word.split(" ")[0].lower()]
            duration = _seconds(started_at, _when(ended))
        elif started_at:
            status = "running" if active else "failed"
            duration = _seconds(started_at, now) if active else None
        else:
            status, duration = ("pending" if active else "not_run"), None
        out.append(
            {
                "key": key,
                "label": label,
                "status": status,
                "started_at": started_at,
                "duration_seconds": duration,
            }
        )
    return out


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def findings(matrix: dict | None, outcome: dict | None, cc: dict | None, research: dict | None):
    """Short facts the run has established so far; empty until there are some."""
    out = []
    if matrix is not None:
        c = matrix.get("counts") or {}
        needs = len(matrix.get("needs") or [])
        out.append(
            f"{_plural(needs, 'client need')} found: {c.get('direct', 0)} direct, "
            f"{c.get('partial', 0)} partial, {c.get('none', 0)} none, "
            f"{c.get('unknown', 0)} unknown"
        )
        services = len(matrix.get("services") or [])
        out.append(f"{_plural(services, 'service')} of the seller found")
    if outcome and outcome.get("outcome"):
        out.append(f"Outcome so far: {outcome['outcome']} (rule {outcome.get('rule')})")
    if cc and cc.get("check_status"):
        out.append(f"Cross-check: {cc['check_status']}")
    if research and research.get("status"):
        reason = research.get("reason")
        out.append(f"Research: {research['status']}" + (f" ({reason})" if reason else ""))
    return [f if len(f) <= MAX_FINDING else f[: MAX_FINDING - 1] + "…" for f in out]


def progress(
    run: dict, state: dict, steps: list[dict], artifacts: dict, active: bool, now: datetime
) -> dict:
    timeline = state.get("timeline") or []
    stage_rows = stages(timeline, active, now)
    first: dict[str, str] = {}
    for s in steps:
        first.setdefault(s["agent"], s["timestamp"])
    last = steps[-1] if steps else None
    start = _when(timeline[0]["timestamp"]) if timeline else None
    end = now if active else _when(timeline[-1]["timestamp"] if timeline else None)
    return {
        "run_id": run["run_id"],
        "status": run["status"],
        "running": active,
        "started_at": run["created_at"],
        "elapsed_seconds": round((end - start).total_seconds(), 1) if start and end else None,
        "current_agent": state.get("current_agent"),
        "current_tool": {"agent": last["agent"], "tool": last["tool"]} if last else None,
        "stages": stage_rows,
        "stages_left": sum(s["status"] in ("pending", "running") for s in stage_rows),
        "agents": [{"agent": a, "started_at": t} for a, t in first.items()],
        "findings": findings(
            artifacts.get("need_matrix"),
            artifacts.get("outcome"),
            artifacts.get("cross_check"),
            artifacts.get("research"),
        ),
    }
