"""What visitors without the access code may see: real past runs the owner marked as
public samples, redacted. Every other run is private (owner, 2026-12-26).

No keys (logs and messages are already redacted), no error contexts, no approver
email, and no full source documents: only a short excerpt around each quoted claim,
enough to highlight the exact quote.
"""

from __future__ import annotations

import re
from collections import Counter

from edge.outcome import MEANINGS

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


RUBRIC_V1_LABEL = "scored with rubric v1"  # runs before decision 0012 (weighted score)


def _parts_with_excerpts(source: str | None, item: dict) -> list[dict]:
    # One entry per cited part, each with its own excerpt, so the Review screen shows
    # separate sentences separately and never as one quote.
    parts = item.get("quote_parts") or ([item["quote"]] if item.get("quote") else [])
    return [{"text": p, "excerpt": excerpt(source, p)} for p in parts]


def evidence(repo, run_id: str) -> dict:
    """Verified and dropped evidence, each verified item with an excerpt of its source, and
    how many sources of each kind the run stored (counts only, no text). New runs: every
    cited item of the need matrix (decision 0012). Runs before it: their scored claims."""
    sources = repo.list_sources(run_id)
    by_kind = dict(sorted(Counter(sid.split(":", 1)[0] for sid in sources).items()))
    matrix = repo.get_artifact(run_id, "need_matrix")
    if matrix:
        from edge.needs import evidence_summary

        summary = evidence_summary(matrix)
        groups = [
            ("service", matrix.get("services")),
            ("need", matrix.get("needs")),
            ("fact", matrix.get("facts")),
            ("limit", matrix.get("limits")),
            ("timing", (matrix.get("timing") or {}).get("signals")),
        ]
        verified = []
        for item, rows in groups:
            for row in rows or []:
                source = sources.get(row.get("source_id") or "")
                verified.append(
                    {
                        "item": item,
                        "id": row.get("id") or row.get("kind"),
                        "statement": row.get("statement") or row.get("value"),
                        "source_id": row.get("source_id"),
                        "sentences": row.get("sentences"),
                        "quote": row.get("quote"),
                        "excerpt": excerpt(source, row.get("quote", "")),
                        "parts": _parts_with_excerpts(source, row),
                    }
                )
        return {
            "rubric_version": (repo.get_artifact(run_id, "outcome") or {}).get(
                "rubric_version", "2"
            ),
            "summary": {k: summary[k] for k in ("total", "verified", "dropped", "failure_rate")},
            "sources_by_kind": by_kind,
            "note": summary["note"],
            "verified": verified,
            "dropped": list(matrix.get("dropped") or []),
        }

    scoring = repo.get_artifact(run_id, "scoring") or {}
    ev = scoring.get("evidence") or {}

    def with_excerpt(claim: dict) -> dict:
        keys = ("dimension", "side", "statement", "source_id", "sentences", "quote")
        out = {k: claim.get(k) for k in keys}
        if "reason" in claim:
            out["reason"] = claim["reason"]
        source = sources.get(claim.get("source_id") or "")
        out["excerpt"] = excerpt(source, claim.get("quote", ""))
        out["parts"] = _parts_with_excerpts(source, claim)
        return out

    return {
        "rubric_version": "1",
        "summary": {k: ev.get(k) for k in ("total", "verified", "dropped", "failure_rate")},
        "sources_by_kind": by_kind,
        "note": ev.get("note"),
        "verified": [with_excerpt(c) for c in ev.get("verified_claims") or []],
        "dropped": [with_excerpt(c) for c in ev.get("dropped_claims") or []],
    }


def scoring(repo, run_id: str) -> dict | None:
    """Runs before decision 0012 only ("scored with rubric v1"): the weighted score's
    breakdown per dimension and the rule behind its status. None for newer runs, which
    have an outcome instead. Claims are left out: `evidence` serves them with excerpts."""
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
        "label": RUBRIC_V1_LABEL,
        # rubric v1's fixed rule (edge/scoring.py, removed with decision 0012)
        "min_coverage": 0.6,
        "required_dimensions": ["target_priority_demands"],
        "insufficient_dimensions": data.get("insufficient_dimensions") or [],
        "failed_dimensions": data.get("failed_dimensions") or [],
        "dimensions": dims,
    }


APPROVER = "Approver"  # what visitors see in place of an approver's name or email
REQUESTER = "Requester"  # in place of the name of whoever started a run


def _hide_actors(detail: dict) -> dict:
    out = {}
    for k, v in detail.items():
        if k == "zoho_user" and v:
            out[k] = {"verified": True}
        elif ("actor" in k or "email" in k) and v:
            out[k] = APPROVER
        else:
            out[k] = v
    return out


def redact_status(payload: dict) -> dict:
    """A status payload as visitors see it: no error context or id, and no person's name
    or email anywhere (decision, override, audit, who stopped it)."""
    out = dict(payload)
    if out.get("decision"):
        out["decision"] = _hide_actors(dict(out["decision"]))
    if out.get("override"):
        out["override"] = _hide_actors(dict(out["override"]))
    if out.get("final") and out["final"].get("decision"):
        out["final"] = {**out["final"], "decision": _hide_actors(dict(out["final"]["decision"]))}
    for key in ("final", "pipeline_output"):  # Zoho's own words are not for visitors
        if (out.get(key) or {}).get("crm"):
            crm = {
                k: v
                for k, v in out[key]["crm"].items()
                if k not in ("error", "message", "ui_message")
            }
            out[key] = {**out[key], "crm": crm}
    from edge.finished import for_visitors

    out["finished"] = for_visitors(out.get("finished"))
    out["lead"] = out["sync"] = None
    for key in ("errors", "recovered_errors"):
        out[key] = [
            {k: v for k, v in e.items() if k not in ("context", "error_id")}
            | ({"error_message": "The sync with Zoho failed."} if e.get("stage") == "crm" else {})
            for e in out.get(key) or []
        ]
    if out.get("stopped_by"):
        out["stopped_by"] = None
    if (out.get("pipeline_output") or {}).get("outreach"):  # drafts are for signed-in people
        out["pipeline_output"] = {**out["pipeline_output"], "outreach": None}
    out["audit"] = redact_audit(out.get("audit") or [])
    return out


def run_summary(
    run: dict,
    pipeline: dict | None,
    decision: dict | None,
    public_sample: bool = False,
) -> dict:
    """One row of the runs list. New runs show their outcome; runs before decision 0012
    show their weighted score, labelled "scored with rubric v1"."""
    pipeline = pipeline or {}
    scores = pipeline.get("scores") or {}
    outcome = pipeline.get("outcome") or {}
    return {
        "run_id": run["run_id"],
        "org_name": run["org_name"],
        "principal_name": run.get("principal_name"),
        "status": run["status"],
        "review_status": run.get("review_status"),
        "created_at": run["created_at"],
        # A run starts when it is created (one run at a time; a busy server refuses it).
        "started_at": run["created_at"],
        "rubric_version": outcome.get("rubric_version") if outcome else ("1" if scores else None),
        "rubric_label": RUBRIC_V1_LABEL if scores and not outcome else None,
        "outcome": outcome.get("outcome"),
        "outcome_meaning": MEANINGS.get(outcome.get("outcome")),
        "rule": outcome.get("rule"),
        "check_status": pipeline.get("check_status"),
        "initial_score": scores.get("initial_score"),
        "reviewed_score": scores.get("reviewed_score"),
        "classification": pipeline.get("classification"),
        "crm_status": (pipeline.get("crm") or {}).get("status"),
        "decision": (decision or {}).get("decision"),
        "public_sample": public_sample,
    }


# ── run data for the UI (owner, 2026-12-26) ────────────────────────────────


def redact_audit(entries: list[dict]) -> list[dict]:
    """Audit entries as visitors see them: no approver's name or email."""
    out = []
    for entry in entries or []:
        entry = dict(entry)
        detail = dict(entry.get("detail") or {})
        if str(entry.get("event")).startswith("crm_"):
            detail = {k: v for k, v in detail.items() if k not in ("error", "code", "http_status")}
        if entry.get("event") == "run_started":
            # The person's name and the document names stay private: counts only.
            for k in ("client_documents", "seller_documents"):
                if isinstance(detail.get(k), list):
                    detail[k] = len(detail[k])
            if entry.get("actor"):
                entry["actor"] = REQUESTER
            out.append({**entry, "detail": detail})
            continue
        if detail.get("zoho_user"):
            entry["actor"] = VERIFIED_APPROVER
        elif entry.get("actor"):
            entry["actor"] = REQUESTER if entry.get("event") == "stopped" else APPROVER
        out.append({**entry, "detail": _hide_actors(detail)})
    return out


def safe_errors(rows: list[dict]) -> list[dict]:
    """The error log: time, stage, agent, error type and a safe message only. Never the
    traceback, the context, keys, the access code or quoted document text."""
    from edge.errors import safe_message

    return [
        {
            "error_id": r.get("error_id"),
            "timestamp": r.get("timestamp"),
            "stage": r.get("stage"),
            "agent": r.get("agent"),
            "error_type": r.get("error_type"),
            "message": safe_message(r.get("error_message")),
        }
        for r in rows or []
    ]


def cross_check_counts(cc: dict | None) -> dict | None:
    """Claims sent to the cross-check, by verdict: confirmed, rejected, unchecked (no
    verdict). Advocate and Skeptic challenges are left out: they are judged, not claims
    the outcome rests on. None when the run has no cross-check record."""
    if not cc:
        return None
    verdicts = {v.get("id"): v.get("supported") for v in cc.get("verdicts") or []}
    ids = [c.get("id") for c in cc.get("claims") or [] if c.get("kind") != "challenge"]
    confirmed = sum(verdicts.get(i) is True for i in ids)
    rejected = sum(verdicts.get(i) is False for i in ids)
    return {
        "confirmed": confirmed,
        "rejected": rejected,
        "unchecked": len(ids) - confirmed - rejected,
    }


MIN_STRENGTH_CLAIMS = 5


def evidence_strength(cc: dict | None, matrix: dict | None) -> dict:
    """Confirmed claims over all claims sent to the cross-check, unchecked ones counted as
    not confirmed and challenges left out: Low under 50%, Medium 50-79%, High 80% or
    more. Shown to people only; the outcome never reads it (decision 0012)."""

    def none(reason: str) -> dict:
        return {"percent": None, "confirmed": None, "total": None, "band": None, "reason": reason}

    needs = [n for n in (matrix or {}).get("needs") or [] if not n.get("unconfirmed")]
    if not needs:
        return none("No proven client need, so there is nothing to weigh.")
    counts = cross_check_counts(cc)
    if counts is None:
        return none("The run was not cross-checked.")
    total = sum(counts.values())
    if total and not counts["confirmed"] + counts["rejected"]:
        return none("The claims couldn't be checked")
    if total < MIN_STRENGTH_CLAIMS:
        return none(f"Fewer than {MIN_STRENGTH_CLAIMS} claims were sent to the cross-check.")
    percent = round(100 * counts["confirmed"] / total)
    band = "High" if percent >= 80 else "Medium" if percent >= 50 else "Low"
    return {
        "percent": percent,
        "confirmed": counts["confirmed"],
        "total": total,
        "band": band,
        "reason": None,
    }


PRIVATE_SOURCE_KINDS = ("client_doc", "principal_doc")
MIN_SNIPPET = 20  # a shorter snippet could match by chance


def _norm(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def source_links(repo, run_id: str, matrix: dict | None) -> list[dict]:
    """Each public source with the links behind it where they are known: a news source
    whose text starts with a saved link's title, a web source whose text contains a saved
    link's snippet, and a page the Researcher read (its url). No link is guessed; client
    and principal documents are never listed. Source text is not returned."""
    from edge.search import collected_links, direct_url

    links = collected_links(repo, run_id)
    found_pages = {}
    m = matrix or {}
    items = [x for k in ("needs", "facts", "requirements") for x in m.get(k) or []]
    items += (m.get("timing") or {}).get("signals") or []
    for x in items:
        sid = x.get("source_id") or ""
        if sid.startswith("research_page") and x.get("url"):
            found_pages.setdefault(sid, x["url"])
    out = []
    for sid, text in repo.list_sources(run_id).items():
        kind = sid.split(":", 1)[0]
        if kind in PRIVATE_SOURCE_KINDS:
            continue
        body, matched = _norm(text), []
        for link in links:
            title, snippet = _norm(link.get("title")), _norm(link.get("snippet"))
            if kind == "news" and link.get("from") == "news" and title and body.startswith(title):
                matched.append(link)
            elif (
                kind.startswith("web_")
                and link.get("from") == "web"
                and len(snippet) >= MIN_SNIPPET
                and snippet in body
            ):
                matched.append(link)
        # publisher: the name the search result gave (news, runs from 2026-12-27; null
        # before); direct_url: the link when it is not a Google redirect, else null.
        rows = [
            {
                "url": x["url"],
                "title": x.get("title") or None,
                "publisher": x.get("publisher") or None,
                "direct_url": direct_url(x["url"]),
            }
            for x in matched
        ]
        if sid in found_pages:
            url = found_pages[sid]
            rows.append({"url": url, "title": None, "publisher": None,
                         "direct_url": direct_url(url)})  # fmt: skip
        out.append({"source_id": sid, "kind": kind, "links": rows})
    return out
