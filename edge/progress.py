"""A run's progress for the UI to poll (owner, 2026-12-26): the fixed stages with their
status and times, each agent's first start, the current tool and short real findings.
Built from the run's timeline, steps and a few small artifacts; never from the sources
or the evidence, so it stays cheap to call every few seconds. Pure code."""

from __future__ import annotations

import re
from datetime import datetime

from edge.activity import LINES_KEY, ending_line, lines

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


def stages(timeline: list[dict], active: bool, now: datetime, stopped: bool = False) -> list[dict]:
    """Each fixed stage: pending (not reached, run active), running, done, failed,
    skipped, or not_run (never reached and the run has stopped). A stage started and
    never ended is failed once the run has ended, or stopped if a person stopped it."""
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
        ended = None
        if ends:
            word, ended = ends[-1]
            status = _ENDS[word.split(" ")[0].lower()]
            duration = _seconds(started_at, _when(ended))
        elif started_at:
            status = "running" if active else "stopped" if stopped else "failed"
            duration = _seconds(started_at, now) if active else None
        else:
            status, duration = ("pending" if active else "not_run"), None
        out.append(
            {
                "key": key,
                "label": label,
                "status": status,
                "started_at": started_at,
                "ended_at": ended,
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


# ── agents: their times, from the stage they run in (owner, 2026-12-27) ──
# (agent id, name, stage key). The Advocate and the Skeptic share the review stage, and
# the Auditor and the Reporter share the report stage: each pair runs in one step, so
# each agent gets the whole step's times, marked shared. The Auditor's note is stored
# when the step ends, so it cannot split the step (it gave the Reporter 0 s).
AGENTS: tuple[tuple[str, str, str], ...] = (
    ("company_analyst", "Company Analyst", "company_context"),
    ("client_collector", "Client Collector", "client_collection"),
    ("client_synthesizer", "Client Synthesizer", "client_synthesis"),
    ("scorer", "Scorer", "need_matching"),
    ("advocate", "Advocate", "review"),
    ("skeptic", "Skeptic", "review"),
    ("researcher", "Researcher", "research"),
    ("auditor", "Auditor", "report"),
    ("reporter", "Reporter", "report"),
    ("outreach_strategist", "Outreach Strategist", "outreach"),
)
SHARED = {
    "advocate": "skeptic",
    "skeptic": "advocate",
    "auditor": "reporter",
    "reporter": "auditor",
}


def agent_times(stage_rows: list[dict], now: datetime) -> list[dict]:
    """Each agent's start, end and duration, from its stage. Null when the stage never
    started. Agents that run inside one step share its times (`shared_with`). A duration
    is null, never 0 s, when the step's start and end were logged at the same instant:
    no time was measured between them."""
    by_key = {s["key"]: s for s in stage_rows}
    out = []
    for agent, name, key in AGENTS:
        st = by_key.get(key) or {}
        start, end, status = st.get("started_at"), st.get("ended_at"), st.get("status")
        running = status == "running"
        duration = _seconds(start, now if running else _when(end))
        if not running and start and start == end:
            duration = None
        out.append(
            {
                "agent": agent,
                "name": name,
                "stage": key,
                "status": status,
                "started_at": start,
                "ended_at": end if not running else None,
                "duration_seconds": duration,
                "shared_with": SHARED.get(agent),
            }
        )
    return out


# ── safe live events (owner, 2026-12-27) ──
# Only text code writes: stage names, tool names, research actions with their query or
# public URL and any refusal, counts and statuses. Never an agent's free text, a tool's
# output, page text or uploaded document text.
TOOL_NAMES = {
    "retrieve_principal_company_context": "seller documents",
    "retrieve_target_client_internal_docs": "client documents",
    "fetch_target_client_info": "web search",
    "fetch_target_client_latest_news": "news search",
}
MAX_EVENTS = 60
MAX_EVENT = 200


def _cut(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= MAX_EVENT else text[: MAX_EVENT - 1] + "…"


def research_step_text(step: dict) -> tuple[str, str]:
    """(kind, text) for one Researcher step: its action and item, the query or public
    URL, and a refusal or the check's one-word answer; never page text."""
    what = step.get("query") or step.get("url") or ""
    text = f"Step {step.get('n')}: {step.get('action')} [{step.get('item')}] {what}".rstrip()
    if step.get("rejected"):
        return "stopped", f"{text} (refused: {step['rejected']})"
    answer = (step.get("check") or {}).get("answer")
    return "step", text + (f" (checked: {answer})" if answer else "")


def research_step_fields(step: dict) -> dict:
    """The structured fields of one Researcher step (owner, 2026-12-27): action, item,
    query or public URL, whether a rule refused it and the rule's reason, and the check's
    one-word answer. From 2027-01-01 also its number, the page's title and site, how many
    results a search gave, and its start and duration (null for older steps). Code-written
    values only; never page text or the model's reason. From 2027-01-02 also the kind of
    item, whether a page that failed the company check names the company, and whether the
    search or the page read failed."""
    rejected = step.get("rejected")
    return {
        "action": step.get("action"),
        "item": step.get("item"),
        "direction": step.get("direction"),
        "query": step.get("query") or None,
        "url": step.get("url") or None,
        "refused": bool(rejected),
        "reason": rejected or None,
        "answer": (step.get("check") or {}).get("answer"),
        "n": step.get("n"),
        "title": step.get("title"),
        "site": step.get("site"),
        "result_count": step.get("result_count"),
        "started_at": step.get("started_at"),
        "duration_ms": step.get("duration_ms"),
        "item_kind": step.get("item_kind"),
        "names_company": step.get("names_company"),
        "failed": step.get("status") == "error",
    }


_STEP_TEXT = re.compile(
    r"^Step \d+: (?P<action>\S+) \[(?P<item>[^\]]*)\] ?(?P<what>.*?)"
    r"(?: \((?P<how>refused|checked): (?P<note>.*)\))?$"
)


def _parse_step_text(text: str) -> dict:
    """The structured fields back from a live step-log line written by research_step_text;
    empty when the line has another shape (old events show as a plain line). Only for
    steps logged before run_steps.data_json existed."""
    m = _STEP_TEXT.match(str(text or ""))
    if not m:
        return {}
    what, how, note = m["what"].strip(), m["how"], m["note"]
    url = what if what.startswith(("http://", "https://")) else None
    return {
        "action": m["action"],
        "item": m["item"] or None,
        "direction": None,  # not in the live line; the stored record has it
        "query": None if url else (what or None),
        "url": url,
        "refused": how == "refused",
        "reason": note if how == "refused" else None,
        "answer": note if how == "checked" else None,
    }


def events(timeline: list[dict], steps: list[dict], research: dict | None) -> list[dict]:
    """What happened, in order: stage starts and ends, tool calls, the scorer's counts and
    outcome, the cross-check status, each Researcher step and each time a rule refused
    one of its actions. Researcher steps come from the step log's saved fields; in older
    runs from the research record, or from the log's text while there is no record."""
    from edge.errors import safe_message

    out = []
    # Steps saved with their own fields, each once: a step is logged again after its check.
    saved = {
        s["data"]["n"]: s
        for s in steps or []
        if s["agent"] == "researcher" and s["kind"] == "research" and s.get("data")
    }
    for e in timeline or []:
        name, _, word = str(e.get("stage") or "").partition(_SEP)
        kind = "stage"
        if word.lower().startswith("failed"):
            kind = "failed"
        out.append({"at": e.get("timestamp"), "agent": None, "kind": kind,
                    "text": _cut(f"{name.strip()}: {word.strip() or 'started'}")})  # fmt: skip
    for s in steps or []:
        agent, tool, kind, at = s["agent"], s["tool"], s["kind"], s["timestamp"]
        if kind in ("tool_start", "tool_end") and agent != "cross_check":
            verb = "Started" if kind == "tool_start" else "Finished"
            out.append({"at": at, "agent": agent, "kind": "tool",
                        "text": f"{verb}: {TOOL_NAMES.get(tool, tool)}"})  # fmt: skip
        elif kind == "milestone" and (agent, tool) in (("scorer", "need_matrix"),):
            out.append({"at": at, "agent": agent, "kind": "milestone", "text": _cut(s["detail"])})
        elif kind == "milestone" and (agent, tool) == ("scorer", "outcome"):
            head = str(s["detail"]).split(";")[0].split(" (rule ")[0]
            rule = str(s["detail"]).partition(" (rule ")[2].partition(":")[0]
            out.append({"at": at, "agent": agent, "kind": "milestone",
                        "text": _cut(head + (f" (rule {rule})" if rule.isdigit() else ""))})  # fmt: skip
        elif agent == "cross_check" and kind in ("milestone", "warning"):
            status = str(s["detail"]).split(":")[0]
            out.append({"at": at, "agent": agent, "kind": "milestone",
                        "text": _cut(f"Cross-check: {status}")})  # fmt: skip
        elif agent == "researcher" and kind == "research" and s.get("data"):
            data = s["data"]
            if saved[data["n"]] is s:
                out.append({"at": data.get("started_at") or at, "agent": agent,
                            "kind": "stopped" if data.get("refused") else "step",
                            "text": _cut(s["detail"])} | data)  # fmt: skip
        elif kind in ("ai_wait", "ai_ok"):
            out.append({"at": at, "agent": agent,
                        "kind": "warning" if kind == "ai_wait" else "milestone",
                        "text": _cut(s["detail"])})  # fmt: skip
        elif agent == "researcher" and kind == "research" and not research:
            out.append({"at": at, "agent": agent,
                        "kind": "stopped" if "(refused:" in s["detail"] else "step",
                        "text": _cut(s["detail"])} | _parse_step_text(s["detail"]))  # fmt: skip
        elif kind in ("warning", "error") and agent != "researcher":
            out.append({"at": at, "agent": agent, "kind": "warning",
                        "text": _cut(safe_message(s["detail"]))})  # fmt: skip
    for st in [] if saved else (research or {}).get("steps") or []:
        kind, text = research_step_text(st)
        out.append({"at": st.get("started_at"), "agent": "researcher", "kind": kind,
                    "text": _cut(text)} | research_step_fields(st))  # fmt: skip
    if research and research.get("status"):
        # ended_at is stored from 2026-12-27; older runs have none and stay null.
        out.append({"at": research.get("ended_at"), "agent": "researcher", "kind": "milestone",
                    "text": _cut(f"Research {research['status']}: "
                                 f"{safe_message(research.get('reason') or '')}")})  # fmt: skip
    timed = [e for e in out if e["at"]]
    timed.sort(key=lambda e: e["at"])
    return (timed + [e for e in out if not e["at"]])[-MAX_EVENTS:]


def ended_at(run: dict, timeline: list[dict], audit: list[dict]) -> str | None:
    """When an ended run really ended. A stop is in the audit log; a failed run changes no
    more after it ends; a finished one wrote its last stage then (a decision comes later)."""
    if run["status"] == "stopped":
        return next((e["created_at"] for e in audit if e["event"] == "stopped"), None)
    if run["status"] == "failed":
        return run.get("updated_at")
    return timeline[-1]["timestamp"] if timeline else None


def progress(
    run: dict,
    state: dict,
    steps: list[dict],
    artifacts: dict,
    active: bool,
    now: datetime,
    audit: list[dict] = (),
    tries: int | None = None,
    owner: bool = False,
) -> dict:
    """`tries` is how often the AI was asked before the run failed, when that was saved.
    Only the owner sees who stopped a run."""
    timeline = state.get("timeline") or []
    stage_rows = stages(timeline, active, now, run["status"] == "stopped")
    first: dict[str, str] = {}
    for s in steps:
        first.setdefault(s["agent"], s["timestamp"])
    last = steps[-1] if steps else None
    ended = None if active else ended_at(run, timeline, audit)
    stopped_by = (run.get("stopped_by") or None) if owner else None
    research = artifacts.get("research")
    if state.get(LINES_KEY):
        shown = lines(steps, run["org_name"], run.get("principal_name") or "")
    else:
        shown = events(timeline, steps, research)
    if last_line := None if active else ending_line(run, ended, tries, stopped_by):
        shown = [*shown, last_line]
    return {
        "run_id": run["run_id"],
        "status": run["status"],
        "running": active,
        "stopping": active and bool(run.get("stop_requested_at")),
        "started_at": run["created_at"],
        "elapsed_seconds": _seconds(run["created_at"], now if active else _when(ended)),
        "stopped_by": stopped_by,
        "current_agent": state.get("current_agent"),
        "current_tool": {"agent": last["agent"], "tool": last["tool"]} if last else None,
        "stages": stage_rows,
        "stages_left": sum(s["status"] in ("pending", "running") for s in stage_rows),
        "agents": [{"agent": a, "started_at": t} for a, t in first.items()],
        "agent_times": agent_times(stage_rows, now),
        "events": shown[-MAX_EVENTS:],
        "findings": findings(
            artifacts.get("need_matrix"),
            artifacts.get("outcome"),
            artifacts.get("cross_check"),
            artifacts.get("research"),
        ),
    }
