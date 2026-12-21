"""Export one run as a short, redacted JSON summary (read-only).

    python scripts/export_run.py <run_id>

Prints at most 150 lines: final score and status, each dimension (value, status,
method), each claim (dimension, source_id, verified yes/no, quote cut to 120
characters), review findings (accepted or rejected, with the reason), LLM calls per
stage, and short errors. Never prints keys, tracebacks or long document text. It only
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
    scoring = repo.get_artifact(run_id, "scoring") or {}
    review = repo.get_artifact(run_id, "review") or {}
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
    errors = repo.list_errors(run_id)
    usage = repo.usage_summary(run_id)
    gemini = usage.get("gemini", {})

    return {
        "run_id": run_id,
        "status": run.get("status"),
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
