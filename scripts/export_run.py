"""Export one run as a short, redacted JSON summary (read-only).

    python scripts/export_run.py <run_id>

Prints at most 150 lines: the outcome and the rule that fired (decision 0012), the
deal-breaker checks and need counts, each cited item (kind, id, source_id, verified
yes/no, quote cut to 120 characters), review challenges (accepted or rejected, with the
reason), LLM calls per stage, and short errors. Runs made before decision 0012 print
their score and dimensions instead, labelled "scored with rubric v1". Never prints keys, tracebacks or long document text. It only
reads the database (no migrations, no writes) and makes no network calls.

Exit code 0 = printed, 2 = run not found or bad arguments.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_LINES = 150
QUOTE_CHARS = 120
ERROR_CHARS = 200
MAX_ERRORS = 10


def _cut(text, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def build_summary(repo, run_id: str) -> dict | None:
    """The export as a dict, or None if the run does not exist."""
    from edge.errors import public_message
    from edge.run_summary import calls_per_stage

    run = repo.get_run(run_id)
    if not run:
        return None
    review = repo.get_artifact(run_id, "review") or {}
    outcome = repo.get_artifact(run_id, "outcome")
    errors = repo.list_errors(run_id)
    usage = repo.usage_summary(run_id)
    gemini = usage.get("gemini", {})
    tail = {
        "llm_calls": {
            "gemini_total": gemini.get("calls", 0),
            "cache_hits": gemini.get("cache_hits", 0),
            "per_stage": calls_per_stage(gemini.get("by_node", {})),
        },
        "other_usage": {
            p: {"units": u.get("units", 0), "calls": u.get("calls", 0)}
            for p, u in usage.items()
            if p != "gemini"
        },
        "errors": [
            {
                "stage": e.get("stage"),
                "agent": e.get("agent"),
                "resolved": e.get("resolved"),
                "message": _cut(public_message(e.get("error_message")), ERROR_CHARS),
            }
            for e in errors[-MAX_ERRORS:]
        ],
        "errors_total": len(errors),
        "error_message": _cut(public_message(run["error_message"]), ERROR_CHARS)
        if run.get("error_message")
        else None,
    }
    if outcome is not None:
        matrix = repo.get_artifact(run_id, "need_matrix") or {}
        return (
            {"run_id": run_id, "status": run.get("status")}
            | _outcome_summary(
                run, outcome, matrix, review, repo.get_artifact(run_id, "cross_check")
            )
            | tail
        )
    return (
        {"run_id": run_id, "status": run.get("status"), "rubric": "scored with rubric v1"}
        | (_v1_summary(run, repo.get_artifact(run_id, "scoring") or {}, review))
        | tail
    )


def _quote(item: dict) -> str:
    from edge.evidence import QUOTE_JOIN

    return _cut(item.get("quote") or QUOTE_JOIN.join(item.get("quote_parts") or []), QUOTE_CHARS)


def _outcome_summary(
    run: dict, outcome: dict, matrix: dict, review: dict, cc: dict | None = None
) -> dict:
    """Runs decided by the six ordered rules (decision 0012)."""
    from edge.needs import evidence_summary

    signals = (matrix.get("timing") or {}).get("signals") or []
    cited = [
        (kind, item)
        for kind, key in (
            ("service", "services"),
            ("need", "needs"),
            ("fact", "facts"),
            ("limit", "limits"),
        )
        for item in matrix.get(key) or []
    ] + [("timing", {**s, "id": f"timing:{i}"}) for i, s in enumerate(signals)]
    claims = [
        {
            "kind": kind,
            "id": item.get("id") or item.get("kind"),
            "source_id": item.get("source_id"),
            "verified": "yes",
            **({"label": (item.get("match") or {}).get("label")} if kind == "need" else {}),
            "quote": _quote(item),
        }
        for kind, item in cited
    ] + [
        {
            "kind": d.get("item"),
            "id": d.get("id"),
            "source_id": d.get("source_id"),
            "verified": "no",
            "reason": d.get("reason"),
        }
        for d in matrix.get("dropped") or []
    ]
    evidence = evidence_summary(matrix)
    findings = [
        {
            "role": c.get("role"),
            "item": c.get("item"),
            "result": "accepted",
            "reason": _cut(c.get("reason"), QUOTE_CHARS),
            "source_id": c.get("source_id"),
            "quote": _quote(c),
        }
        for c in review.get("accepted") or []
    ] + [
        {
            "role": r.get("role"),
            "item": r.get("item"),
            "result": "rejected",
            "reason": _cut(r.get("reason"), QUOTE_CHARS),
        }
        for r in review.get("rejected") or []
    ]
    return {
        "rubric": f"rubric v{outcome.get('rubric_version')}",
        "final": {
            "outcome": outcome.get("outcome"),
            "rule": outcome.get("rule"),
            "reason": _cut(outcome.get("reason"), QUOTE_CHARS),
            "need_counts": outcome.get("counts"),
            "deal_breakers": {
                k: v.get("status") for k, v in (outcome.get("deal_breakers") or {}).items()
            },
            "timing_in_window": outcome.get("timing_in_window"),
            "supplier_requirements": [
                {k: r.get(k) for k in ("id", "level", "scope", "status", "plan", "basis", "gating")}
                for r in outcome.get("requirements") or []
            ],
            "disputed": outcome.get("disputed") or [],
            "review_status": run.get("review_status"),
            "outcome_before_review": review.get("outcome_before"),
            "check_status": (cc or {}).get("check_status") or "Not cross-checked",
            "check_reason": _cut((cc or {}).get("reason"), QUOTE_CHARS) if cc else None,
            "rejected_by_cross_check": (cc or {}).get("rejected_items") or [],
        },
        "gaps": [_cut(g.get("text"), QUOTE_CHARS) for g in outcome.get("gaps") or []],
        "could_change": [c.get("text") for c in outcome.get("could_change") or []],
        "claims": claims,
        "citation_pass_rate": (
            round(evidence["verified"] / evidence["total"], 3) if evidence["total"] else None
        ),
        "review_findings": findings,
    }


def _v1_summary(run: dict, scoring: dict, review: dict) -> dict:
    """Runs scored before decision 0012 (rubric v1), kept readable as they were."""
    evidence = scoring.get("evidence") or {}

    dimensions = {
        dim: {
            "value": entry.get("cosine_similarity"),
            "status": entry.get("status"),
            "method": entry.get("method"),
            **({"reason": _cut(entry["reason"], 120)} if entry.get("reason") else {}),
        }
        for dim, entry in (scoring.get("reasoning_breakdown") or {}).items()
    }
    claims = [
        {
            "dimension": c.get("dimension"),
            "source_id": c.get("source_id"),
            "verified": "yes",
            "quote": _cut(c.get("quote"), QUOTE_CHARS),
        }
        for c in evidence.get("verified_claims") or []
    ] + [
        {
            "dimension": c.get("dimension"),
            "source_id": c.get("source_id"),
            "verified": "no",
            "reason": c.get("reason"),
            "quote": _cut(c.get("quote"), QUOTE_CHARS),
        }
        for c in evidence.get("dropped_claims") or []
    ]
    moved = {a["dimension"]: a for a in review.get("adjustments") or []}
    findings = [
        {
            "role": f.get("role"),
            "dimension": f.get("dimension"),
            "direction": f.get("direction"),
            "result": "accepted",
            "change": (
                f"{moved[f['dimension']]['before']:.4f} -> {moved[f['dimension']]['after']:.4f}"
                if f.get("dimension") in moved
                else "none"
            ),
            "source_ids": f.get("source_ids") or [],
        }
        for f in review.get("accepted") or []
    ] + [
        {
            "role": r.get("role"),
            "dimension": r.get("dimension"),
            "result": "rejected",
            "reason": r.get("reason"),
        }
        for r in review.get("rejected") or []
    ]
    return {
        "final": {
            "classification": review.get("classification"),
            "reviewed_score": review.get("reviewed_score"),
            "base_score": scoring.get("score"),
            "scoring_status": scoring.get("status"),
            "coverage": scoring.get("coverage"),
            "review_status": run.get("review_status"),
        },
        "dimensions": dimensions,
        "claims": claims,
        "citation_pass_rate": (
            round(evidence["verified"] / evidence["total"], 3) if evidence.get("total") else None
        ),
        "review_findings": findings,
    }


def render(summary: dict, max_lines: int = MAX_LINES) -> list[str]:
    """Top-level keys one per line; list items and dimensions one compact line each.
    Long lists are cut so the whole output stays within max_lines."""
    from edge.logging_setup import redact

    def one(value) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))

    lines = ["{"]
    keys = list(summary)
    for i, key in enumerate(keys):
        value = summary[key]
        comma = "," if i < len(keys) - 1 else ""
        if isinstance(value, list) and value:
            lines.append(f"  {one(key)}: [")
            lines += [f"    {one(v)}," for v in value]
            lines[-1] = lines[-1].rstrip(",")
            lines.append(f"  ]{comma}")
        elif isinstance(value, dict) and value and key in ("dimensions", "final", "llm_calls"):
            lines.append(f"  {one(key)}: {{")
            items = list(value.items())
            lines += [
                f"    {one(k)}: {one(v)}{',' if j < len(items) - 1 else ''}"
                for j, (k, v) in enumerate(items)
            ]
            lines.append(f"  }}{comma}")
        else:
            lines.append(f"  {one(key)}: {one(value)}{comma}")
    lines.append("}")
    lines = [redact(line) for line in lines]
    if len(lines) > max_lines:
        hidden = len(lines) - (max_lines - 1)
        lines = lines[: max_lines - 2] + [f'  "_truncated": "{hidden} more lines not shown"', "}"]
    return lines


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0].startswith("-"):
        print("usage: python scripts/export_run.py <run_id>", file=sys.stderr)
        return 2
    sys.path.insert(0, str(ROOT))
    from dotenv import load_dotenv

    from edge.console import force_utf8
    from edge.repository import get_repository

    force_utf8("stdout", "stderr")
    load_dotenv(ROOT / ".env")  # only for DATABASE_URL; no key is read or printed
    summary = build_summary(get_repository(), args[0])
    if summary is None:
        print(f"run not found: {args[0]}", file=sys.stderr)
        return 2
    for line in render(summary):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
