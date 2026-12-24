"""What visitors without the access code may see: real past runs, redacted.

No keys (logs and messages are already redacted), no error contexts, no approver
email, and no full source documents: only a short excerpt around each quoted claim,
enough to highlight the exact quote.
"""

from __future__ import annotations

import re
from collections import Counter

EXCERPT_CHARS = 200  # context kept on each side of a quote
VERIFIED_APPROVER = "Zoho user (verified)"


def _quote_pattern(quote: str):
    words = (quote or "").split()
    if not words:
        return None
    return re.compile(r"\s+".join(re.escape(w) for w in words), re.IGNORECASE)


def excerpt(source_text: str | None, quote: str) -> dict | None:
    """{'text', 'start', 'end'}: the quote with up to EXCERPT_CHARS of context on each
    side, and the quote's offsets inside `text` for highlighting. None if not found.
    A quote joined from separate sentences is located by its first part."""
    from edge.evidence import QUOTE_JOIN

    pattern = _quote_pattern((quote or "").split(QUOTE_JOIN)[0])
    if not source_text or pattern is None:
        return None
    m = pattern.search(source_text)
    if not m:
        return None
    lo = max(0, m.start() - EXCERPT_CHARS)
    hi = min(len(source_text), m.end() + EXCERPT_CHARS)
    return {
        "text": source_text[lo:hi],
        "start": m.start() - lo,
        "end": m.end() - lo,
        "truncated_before": lo > 0,
        "truncated_after": hi < len(source_text),
    }


def evidence(repo, run_id: str) -> dict:
    """Verified and dropped claims, each with an excerpt of its source, and how many
    sources of each kind the run stored (counts only, no text)."""
    scoring = repo.get_artifact(run_id, "scoring") or {}
    ev = scoring.get("evidence") or {}
    sources = repo.list_sources(run_id)

    def with_excerpt(claim: dict) -> dict:
        keys = ("dimension", "side", "statement", "source_id", "sentences", "quote")
        out = {k: claim.get(k) for k in keys}
        if "reason" in claim:
            out["reason"] = claim["reason"]
        source = sources.get(claim.get("source_id") or "")
        out["excerpt"] = excerpt(source, claim.get("quote", ""))
        # One entry per cited part, each with its own excerpt, so the Review screen shows
        # separate sentences separately and never as one quote.
        parts = claim.get("quote_parts") or ([claim["quote"]] if claim.get("quote") else [])
        out["parts"] = [{"text": p, "excerpt": excerpt(source, p)} for p in parts]
        return out

    return {
        "summary": {k: ev.get(k) for k in ("total", "verified", "dropped", "failure_rate")},
        "sources_by_kind": dict(sorted(Counter(sid.split(":", 1)[0] for sid in sources).items())),
        "note": ev.get("note"),
        "verified": [with_excerpt(c) for c in ev.get("verified_claims") or []],
        "dropped": [with_excerpt(c) for c in ev.get("dropped_claims") or []],
    }


def scoring(repo, run_id: str) -> dict | None:
    """The score's breakdown per dimension, and the rule behind the overall status.
    None before scoring. Claims are left out: `evidence` serves them with excerpts."""
    from edge.scoring import MIN_COVERAGE, REQUIRED_DIMENSIONS

    data = repo.get_artifact(run_id, "scoring")
    if not data:
        return None
    dims = {}
    for dim, entry in (data.get("reasoning_breakdown") or {}).items():
        dims[dim] = {
            "status": entry.get("status"),
            "value": entry.get("cosine_similarity"),
            "weight": entry.get("weight"),
        }
        for key in ("reason", "error"):
            if entry.get(key):
                dims[dim][key] = entry[key]
    return {
        "score": data.get("score"),
        "partial_score": data.get("partial_score"),
        "scored_dimensions": data.get("scored_dimensions"),
        "total_dimensions": data.get("total_dimensions"),
        "status": data.get("status"),
        "coverage": data.get("coverage"),
        "min_coverage": MIN_COVERAGE,
        "required_dimensions": list(REQUIRED_DIMENSIONS),
        "insufficient_dimensions": data.get("insufficient_dimensions") or [],
        "failed_dimensions": data.get("failed_dimensions") or [],
        "dimensions": dims,
    }


def redact_status(payload: dict) -> dict:
    """A status payload as visitors see it."""
    out = dict(payload)
    out["errors"] = [
        {k: v for k, v in e.items() if k != "context"} for e in out.get("errors") or []
    ]
    out["recovered_errors"] = [
        {k: v for k, v in e.items() if k != "context"} for e in out.get("recovered_errors") or []
    ]
    audit = []
    for entry in out.get("audit") or []:
        entry = dict(entry)
        detail = dict(entry.get("detail") or {})
        if detail.get("zoho_user"):
            detail["zoho_user"] = {"verified": True}
            entry["actor"] = VERIFIED_APPROVER
        audit.append({**entry, "detail": detail})
    out["audit"] = audit
    return out


def run_summary(run: dict, pipeline: dict | None, decision: dict | None) -> dict:
    scores = (pipeline or {}).get("scores") or {}
    return {
        "run_id": run["run_id"],
        "org_name": run["org_name"],
        "principal_name": run.get("principal_name"),
        "status": run["status"],
        "review_status": run.get("review_status"),
        "created_at": run["created_at"],
        "initial_score": scores.get("initial_score"),
        "reviewed_score": scores.get("reviewed_score"),
        "classification": (pipeline or {}).get("classification"),
        "crm_status": ((pipeline or {}).get("crm") or {}).get("status"),
        "decision": (decision or {}).get("decision"),
    }
