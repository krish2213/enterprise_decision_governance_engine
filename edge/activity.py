"""The live activity of a run, one plain sentence per step (owner, 2027-01-02, decision
0020). Every sentence is built from fields code saved with the step (run_steps.data_json),
never from the step's text. A field that was not saved is left out of the sentence. Only
the fields in SAFE_FIELDS reach the page. Pure code.

Runs from before these fields carry no `LINES_KEY` in their state and keep the older
events of edge/progress.py."""

from __future__ import annotations

from collections import Counter

from edge.lead_text import possessive

LINES_KEY = "activity_lines"  # in a run's state: its steps carry the fields read here

NEWS_TOOL = "fetch_target_client_latest_news"
WEB_TOOL = "fetch_target_client_info"

SAFE_FIELDS = (
    "documents", "prospect_documents", "services", "certificates", "news_items", "web_topics",
    "needs", "review_status", "disputed", "confirmed", "rejected", "unchecked", "status",
    "action", "query", "direction", "result_count", "title", "site", "answer", "item_kind",
    "names_company", "failed", "refused", "reason", "questions",
)  # fmt: skip


def _n(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _count(data: dict, key: str) -> int | None:
    v = data.get(key)
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def found_by_tool(repo, run_id: str, tool: str) -> dict | None:
    """What one of the Client Collector's searches stored: how many news items, or how many
    web topics. Empty when nothing was stored: nothing found and a failed search look the
    same there, so neither is claimed. None for any other tool."""
    if tool not in (NEWS_TOOL, WEB_TOOL):
        return None
    counts = repo.source_counts(run_id)
    if tool == NEWS_TOOL:
        return {"news_items": counts["news"]} if counts.get("news") else {}
    topics = sum(k.startswith("web_") for k in counts)
    return {"web_topics": topics} if topics else {}


# ── one sentence per step: (icon, sentence, tone), tone None, "refused" or "fail" ──
def _documents(d: dict, org: str, seller: str):
    if not d.get("documents"):
        return None
    whose = f"{possessive(seller)} documents" if seller else "the company documents"
    also = " and the prospect documents" if d.get("prospect_documents") else ""
    return "file", f"Company Analyst opened {whose}{also}", None


def _company(d: dict, org: str, seller: str):
    services, certs = _count(d, "services"), _count(d, "certificates")
    parts = [_n(services, "service")] if services is not None else []
    if certs is not None:
        parts.append(_n(certs, "certificate") if certs else "no certificates")
    return (
        "done",
        f"{' and '.join(parts)} found" if parts else "Services and certificates read",
        None,
    )


def _news(d: dict, org: str, seller: str):
    n = _count(d, "news_items")
    return "news", "Client Collector searched the news" + (f": {_n(n, 'item')}" if n is not None else ""), None  # fmt: skip


def _web(d: dict, org: str, seller: str):
    n = _count(d, "web_topics")
    return "web", "Client Collector searched the web" + (f": {_n(n, 'topic')}" if n is not None else ""), None  # fmt: skip


def _retry(d: dict, org: str, seller: str):
    return "search", "No need was proven yet. Client Synthesizer is reading again", None


def _needs(d: dict, org: str, seller: str):
    n = _count(d, "needs")
    if n is None:
        return "done", "Scorer compared the needs with the services", None
    return "done", f"Scorer compared {_n(n, 'need')} with the services" if n else "No need was proven", None  # fmt: skip


_DISPUTED = {"need": "need", "requirement": "supplier requirement", "timing": "timing signal",
             "check": "deal-breaker check"}  # fmt: skip


def item_kind(item: str) -> str:
    """What a review item id stands for; the id itself is never shown."""
    if item[:1] in "NR" and item[1:2].isdigit():
        return "need" if item[0] == "N" else "requirement"
    return "timing" if item.startswith("timing") else "check"


def _review(d: dict, org: str, seller: str):
    if d.get("review_status") == "disabled":
        return "question", "The review is turned off on this server", None
    if d.get("review_status") == "skipped":
        return "question", "Advocate and Skeptic had nothing to challenge", None
    if d.get("review_status") == "failed":
        return "warning", "The review couldn\u2019t be finished", "fail"
    line = "Advocate and Skeptic challenged the result"
    disputed = d.get("disputed")
    if not isinstance(disputed, dict):
        return "question", line, None
    parts = [_n(disputed[k], word) for k, word in _DISPUTED.items() if disputed.get(k)]
    what = ", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else "".join(parts)
    return "question", f"{line}: {what + ' disputed' if what else 'nothing disputed'}", None


def _quality(d: dict, org: str, seller: str):
    if d.get("status") == "Not cross-checked":
        return "warning", "Quality Assurance couldn\u2019t check the claims", "fail"
    yes, no, left = (_count(d, k) for k in ("confirmed", "rejected", "unchecked"))
    if yes is None or no is None or left is None:
        return "checks", "Quality Assurance checked the claims", None
    line = f"Quality Assurance confirmed {yes} of {_n(yes + no + left, 'claim')}"
    return "checks", line + (f", {left} not checked" if left else ""), None


def _search(d: dict, org: str, seller: str):
    lead = {
        "outdated": "Searched for signs the plan was dropped",
        "oppose": "Searched for evidence against it",
    }.get(d.get("direction"))
    if not lead:
        lead = f"Searched \u201c{d['query']}\u201d" if d.get("query") else "Searched the web"
    n = _count(d, "result_count")
    if d.get("failed"):
        return "warning", f"{lead}: the search failed", "fail"
    return "search", lead + ("" if n is None else f": {_n(n, 'result')}" if n else ": none"), None


def _page(d: dict, org: str, seller: str):
    title, site, answer = d.get("title"), d.get("site"), d.get("answer")
    if not title:
        what = f"an article on {site}" if site else "an article"
        if d.get("failed"):
            return "warning", f"Couldn\u2019t open {what}", "fail"
        return "news", f"Read {what}", None
    where = f"\u201c{title}\u201d" + (f", {site}" if site else "")
    if d.get("failed"):
        return "warning", f"Couldn\u2019t open {where}", "fail"
    if d.get("names_company") is False and org:
        named = f"\u201c{title}\u201d doesn\u2019t name {org}" + (f", {site}" if site else "")
        return "news", named, None
    if answer == "confirmed":
        what = "the need" if d.get("item_kind") in ("need", "priorities") else "proof"
        return "news", f"Found {what} in {where}", None
    if answer == "refuted":
        return "news", f"Found evidence against it in {where}", None
    if answer == "not_found":
        return "news", f"No proof found in {where}", None
    return "news", f"Read {where}", None


def _docs(d: dict, org: str, seller: str):
    line = f"Researcher read {possessive(seller)} documents" if seller else "Researcher read the company documents"  # fmt: skip
    if d.get("failed"):
        return "warning", "The company documents couldn\u2019t be read again", "fail"
    found = {"confirmed": ": proof found", "refuted": ": evidence against it",
             "not_found": ": no proof found"}.get(d.get("answer"), "")  # fmt: skip
    return "file", line + found, None


def _research_step(d: dict, org: str, seller: str):
    if d.get("refused"):
        return "refused", "Sent back by a rule" + (f": {d['reason']}" if d.get("reason") else ""), "refused"  # fmt: skip
    make = {"search": _search, "read_page": _page, "read_docs": _docs}.get(d.get("action"))
    return make(d, org, seller) if make else None


def _research_end(d: dict, org: str, seller: str):
    why = f": {d['reason']}" if d.get("reason") else ""
    if d.get("status") == "failed":
        return "warning", f"Research stopped early{why}", "fail"
    return ("search", f"Research skipped{why}", None) if d.get("status") == "skipped" else None


def _report(d: dict, org: str, seller: str):
    return "file", "Report written", None


def _emails(d: dict, org: str, seller: str):
    if d.get("status") == "failed":
        return "warning", "The emails couldn\u2019t be written", "fail"
    if d.get("status") == "skipped":
        return "mail", "No emails are written for this outcome", None
    if d.get("status") == "sent_back":
        return "refused", "An email draft was sent back by a check", "refused"
    n = _count(d, "questions")  # analyses from before 2027-01-02
    if not n:
        return "mail", "Emails drafted", None
    return "mail", f"Emails and {_n(n, 'first-call question')} drafted", None


# (agent, tool) of a step that carries fields -> its sentence.
_LINES = {
    ("company_analyst", "documents"): _documents,
    ("company_analyst", "company_context"): _company,
    ("client_collector", NEWS_TOOL): _news,
    ("client_collector", WEB_TOOL): _web,
    ("client_synthesizer", "need_retry"): _retry,
    ("scorer", "need_matrix"): _needs,
    ("auditor", "review"): _review,
    ("cross_check", "cross_check"): _quality,
    ("researcher", "research"): _research_end,
    ("reporter", "reasoning"): _report,
    ("outreach_strategist", "outreach_generation"): _emails,
}


def line(step: dict, org: str = "", seller: str = "") -> dict | None:
    """One step as the page shows it, or None when it has no line."""
    agent, tool, kind, data = step["agent"], step["tool"], step["kind"], step.get("data")
    safe = {}
    if kind in ("ai_wait", "ai_ok"):  # fixed sentences of edge/calls.py
        wait = kind == "ai_wait"
        said = ("warning" if wait else "done", step["detail"], "fail" if wait else None)
    elif data is None:
        return None
    else:
        make = _research_step if kind == "research" else _LINES.get((agent, tool))
        said = make(data, org, seller) if make else None
        safe = {k: data[k] for k in SAFE_FIELDS if data.get(k) is not None}
    if not said:
        return None
    icon, text, tone = said
    return safe | {
        "at": data.get("started_at") or step["timestamp"] if kind == "research" else step["timestamp"],
        "agent": agent, "kind": "line", "icon": icon, "text": text, "tone": tone,
    }  # fmt: skip


def lines(steps: list[dict], org: str, seller: str) -> list[dict]:
    """The activity of a run, oldest first. A Researcher step is logged again after its
    check: only the last copy counts."""
    last = {s["data"]["n"]: s for s in steps if s["kind"] == "research" and s.get("data")}
    out = []
    for s in steps:
        if s["kind"] == "research" and s.get("data") and last[s["data"]["n"]] is not s:
            continue
        if made := line(s, org, seller):
            out.append(made)
    return sorted(out, key=lambda e: e["at"] or "")


# ── the line that ends a run ──
AGENT_NAMES = {
    "company_analyst": "Company Analyst", "client_collector": "Client Collector",
    "client_synthesizer": "Client Synthesizer", "scorer": "Scorer", "advocate": "Advocate",
    "skeptic": "Skeptic", "researcher": "Researcher", "auditor": "Reporter",
    "reporter": "Reporter", "outreach_strategist": "Outreach",
}  # fmt: skip


def ending_line(
    run: dict, at: str | None, tries: int | None, stopped_by: str | None
) -> dict | None:
    """What a stopped or failed run shows on top; `stopped_by` is None for visitors."""
    agent = None
    if run["status"] == "stopped":
        icon, tone, text = "stopped", None, f"Stopped by {stopped_by}" if stopped_by else "Stopped"
    elif run["status"] == "failed":
        icon, tone, agent = "warning", "fail", run.get("failed_agent")
        if run.get("fail_reason") == "ai_busy":
            text = "The AI service didn\u2019t answer" + (f" after {_n(tries, 'try', 'tries')}" if tries else "")  # fmt: skip
        elif agent in AGENT_NAMES:
            text = f"{AGENT_NAMES[agent]} couldn\u2019t finish this step"
        else:
            text = "The analysis stopped here"
    else:
        return None
    return {"at": at, "agent": agent, "kind": "ending", "icon": icon, "text": text, "tone": tone}


def disputed_kinds(items: list[str]) -> dict:
    """How many disputed items there are of each kind."""
    return dict(Counter(item_kind(str(i)) for i in items or []))
