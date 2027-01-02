"""Shared helpers for run summaries (scripts/smoke_live.py, scripts/export_run.py)."""

from __future__ import annotations

# Stages of a run. Node names come from main._ROLE_TO_ID and the review's
# Advocate/Skeptic roles; anything else is reported as "other".
STAGES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "context and matching",
        ("company_analyst", "client_collector", "client_synthesizer", "scorer"),
    ),
    ("review and approver note", ("advocate", "skeptic", "auditor")),
    # Groq's calls (provider "groq", node "cross_check"); shown as its own stage.
    ("cross-check", ("cross_check",)),
    ("research", ("researcher", "researcher_check")),
    ("report", ("reporter",)),
    (
        "writers",
        ("writer_headline", "writer_answers", "writer_questions", "writer_story", "writer_reasons"),
    ),
    ("outreach", ("outreach_strategist",)),
)


def calls_per_stage(by_node: dict[str, int]) -> list[dict]:
    """[{stage, calls, by_node}] in pipeline order, plus "other" if any node is unknown."""
    out, seen = [], set()
    for stage, nodes in STAGES:
        seen.update(nodes)
        parts = {n: by_node[n] for n in nodes if by_node.get(n)}
        out.append({"stage": stage, "calls": sum(parts.values()), "by_node": parts})
    other = {n: u for n, u in sorted(by_node.items()) if n not in seen and u}
    if other:
        out.append({"stage": "other", "calls": sum(other.values()), "by_node": other})
    return out
