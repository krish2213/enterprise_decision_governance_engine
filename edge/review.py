"""Deterministic parts of the review step (no LLM, no framework imports).

The reviewer LLM only proposes findings (dimension, direction, reason). Python applies
a bounded change per dimension. A reviewer error, or output with no parseable
findings, is a FAILED review — never reported as "no adjustments".
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from typing import Literal

from pydantic import BaseModel, Field

from edge.errors import public_message
from edge.scoring import INSUFFICIENT, PROCEED_THRESHOLD, WEIGHTS

DEFAULT_MAX_CHANGE = 0.10
_DIRECTIONS = {"increase", "decrease"}


def extract_json_block(text: str):
    """Extract a JSON object from text, stripping markdown fences if present."""
    if not text:
        return None
    text = text.strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


def _to_float(v) -> float | None:
    if isinstance(v, dict):
        if v.get("status") not in (None, "scored"):
            return None
        val = v.get("weighted_score", v.get("score"))
        return None if val is None else float(val)
    return None if v is None else float(v)


def normalise_breakdown(breakdown: dict) -> dict[str, float | None]:
    """Flatten to {dimension: weighted score}; None = no evidence (not adjustable)."""
    return {k: _to_float(v) for k, v in (breakdown or {}).items()}


def parse_findings(texts: Iterable[str], valid_dims: set[str]) -> tuple[list[tuple], bool]:
    """Return (findings, parsed_any). parsed_any is True if at least one message held
    a JSON object with a `findings` list (an empty list is a valid answer)."""
    findings: list[tuple] = []
    seen: set[tuple] = set()
    parsed_any = False
    for text in texts:
        parsed = extract_json_block(text or "")
        if not isinstance(parsed, dict) or not isinstance(parsed.get("findings"), list):
            continue
        parsed_any = True
        for f in parsed["findings"]:
            if not isinstance(f, dict):
                continue
            dim = str(f.get("dimension", "")).strip()
            direction = str(f.get("direction", "")).strip()
            reasoning = str(f.get("reasoning", "")).strip()
            key = (dim, direction)
            if dim and dim in valid_dims and key not in seen:
                seen.add(key)
                findings.append((dim, direction, reasoning))
    return findings, parsed_any


def apply_deterministic_rescore(
    base_breakdown: dict,
    findings: list[tuple],
    threshold: float = PROCEED_THRESHOLD,
    max_change: float = DEFAULT_MAX_CHANGE,
    weights: dict[str, float] = WEIGHTS,
) -> dict:
    """Move each flagged dimension's weighted score by at most `max_change`, clamped
    to [0, weight]. Dimensions without evidence are never adjusted. The score is the
    weighted mean over evidenced dimensions (same as scoring)."""
    new = normalise_breakdown(base_breakdown)
    seen: set[str] = set()
    for dim, direction, _ in findings:
        if dim not in weights or dim in seen or direction not in _DIRECTIONS:
            continue
        if dim in new and new[dim] is None:
            continue
        seen.add(dim)
        current = new.get(dim) or 0.0
        if direction == "increase":
            new[dim] = round(min(weights[dim], current + max_change), 3)
        else:
            new[dim] = round(max(0.0, current - max_change), 3)
    for dim, w in weights.items():
        if new.get(dim) is not None:
            new[dim] = min(new[dim], w)
    coverage = sum(weights.get(d, 0.0) for d, v in new.items() if v is not None)
    total = sum(v for v in new.values() if v is not None)
    if coverage <= 0:
        score = None
    elif abs(coverage - 1.0) < 1e-9:
        score = round(total, 3)
    else:
        score = round(total / coverage, 3)
    return {
        "score": score,
        "proceed": bool(score is not None and score >= threshold),
        "reasoning_breakdown": new,
        "reviewed_dimensions": sorted(seen),
    }


def _classify(score: float | None, scoring_status: str, threshold: float) -> str:
    if scoring_status == INSUFFICIENT or score is None:
        return INSUFFICIENT
    return "proceed" if score >= threshold else "do_not_proceed"


def finalize_review(
    base_score: float | None,
    breakdown: dict,
    findings: list[tuple],
    *,
    parsed_any: bool,
    error: BaseException | None = None,
    scoring_status: str = "scored",
    threshold: float = PROCEED_THRESHOLD,
    max_change: float = DEFAULT_MAX_CHANGE,
) -> dict:
    if error is not None or not parsed_any:
        reason = (
            public_message(f"{type(error).__name__}: {error}")
            if error is not None
            else "Reviewer returned no parseable findings JSON."
        )
        return {
            "base_score": base_score,
            "reviewed_score": base_score,
            "classification": "review_failed",
            "adjustment_reason": f"Review FAILED — the score was not reviewed. Cause: {reason}",
            "reviewed_dimensions": [],
            "review_status": "failed",
            "review_error": reason,
        }

    if findings:
        rescored = apply_deterministic_rescore(
            breakdown, findings, threshold=threshold, max_change=max_change
        )
        reviewed_score = rescored["score"]
        reviewed_dims = rescored["reviewed_dimensions"]
    else:
        reviewed_score, reviewed_dims = base_score, []

    applied = [f for f in findings if f[0] in reviewed_dims]
    if applied:
        parts = []
        for dim, direction, reasoning in applied:
            label = dim.replace("target_", "").replace("_", " ").title()
            word = "upward" if direction == "increase" else "downward"
            parts.append(f"{label} adjusted {word}: {reasoning}")
        adjustment_reason = " ".join(parts)
    else:
        adjustment_reason = (
            "Review completed: the reviewer found no evidence-based reason to adjust any dimension."
        )

    return {
        "base_score": base_score,
        "reviewed_score": reviewed_score,
        "classification": _classify(reviewed_score, scoring_status, threshold),
        "adjustment_reason": adjustment_reason,
        "reviewed_dimensions": sorted(reviewed_dims),
        "review_status": "completed",
        "review_error": None,
    }


# ── Phase 5a: Advocate / Skeptic debate and deterministic arbiter ─────────────
# The two debate roles only propose findings. Everything that decides the result
# (which findings count, how far a score moves, the final score and verdict) is
# below, in plain Python.

ROLES: dict[str, str] = {"advocate": "increase", "skeptic": "decrease"}
MAX_FINDINGS_PER_ROLE = 3
_CONTEXT_VALUE_LIMIT = 500

Ask = Callable[[str, str, str], str]  # (role, system prompt, user prompt) -> reply text


class Finding(BaseModel):
    role: str
    dimension: str
    direction: str
    reasoning: str = ""
    source_ids: list[str] = Field(default_factory=list)


class RejectedFinding(BaseModel):
    role: str
    dimension: str
    reason: str


class Adjustment(BaseModel):
    dimension: str
    direction: str
    before: float
    after: float
    role: str
    reasoning: str
    source_ids: list[str]


class ReviewResult(BaseModel):
    base_score: float | None
    reviewed_score: float | None
    # proceed | do_not_proceed | insufficient_evidence | review_failed
    classification: str
    adjustment_reason: str
    reviewed_dimensions: list[str] = Field(default_factory=list)
    # completed: debate ran | disabled: EDGE_REVIEW_DEBATE=off | skipped: nothing to
    # review (insufficient evidence) | failed: the review did not run to the end
    review_status: Literal["completed", "disabled", "skipped", "failed"]
    review_error: str | None = None
    debate: Literal["on", "off"]
    max_change: float
    adjustments: list[Adjustment] = Field(default_factory=list)
    contested: list[str] = Field(default_factory=list)
    accepted: list[Finding] = Field(default_factory=list)
    rejected: list[RejectedFinding] = Field(default_factory=list)
    reviewed_breakdown: dict = Field(default_factory=dict)


def _dimension_scores(breakdown: dict) -> dict[str, float | None]:
    """Per-dimension score in [0, 1] (scoring's `cosine_similarity` field, used for
    every method); None when the dimension was not scored."""
    out: dict[str, float | None] = {}
    for dim in WEIGHTS:
        entry = (breakdown or {}).get(dim)
        if isinstance(entry, dict) and entry.get("status") == "scored":
            value = entry.get("cosine_similarity")
            out[dim] = None if value is None else float(value)
        else:
            out[dim] = None
    return out


def _verified_sources(verified_claims: Iterable[dict]) -> dict[str, set[str]]:
    by_dim: dict[str, set[str]] = {}
    for c in verified_claims or []:
        if isinstance(c, dict) and c.get("dimension") and c.get("source_id"):
            by_dim.setdefault(str(c["dimension"]), set()).add(str(c["source_id"]))
    return by_dim


def check_findings(
    role: str,
    raw_findings: list,
    scores: dict[str, float | None],
    verified: dict[str, set[str]],
) -> tuple[list[Finding], list[RejectedFinding]]:
    """Keep findings that name a scored dimension, go in this role's direction and cite
    at least one verified claim for that dimension. Unverified citations are dropped."""
    accepted: list[Finding] = []
    rejected: list[RejectedFinding] = []
    seen: set[str] = set()
    for item in raw_findings:
        if not isinstance(item, dict):
            rejected.append(RejectedFinding(role=role, dimension="", reason="not_an_object"))
            continue
        dim = str(item.get("dimension", "")).strip()
        direction = str(item.get("direction", "")).strip().lower()

        def reject(reason: str, dim: str = dim) -> None:
            rejected.append(RejectedFinding(role=role, dimension=dim, reason=reason))

        if dim not in WEIGHTS:
            reject("unknown_dimension")
        elif direction != ROLES[role]:
            reject("wrong_direction")
        elif scores.get(dim) is None:
            reject("insufficient_evidence")
        elif dim in seen:
            reject("duplicate")
        elif len(accepted) >= MAX_FINDINGS_PER_ROLE:
            reject("over_limit")
        else:
            cited = item.get("source_ids") or []
            if isinstance(cited, str):
                cited = [cited]
            ok = [str(s) for s in cited if str(s) in verified.get(dim, set())]
            if not ok:
                reject("no_verified_citation")
                continue
            seen.add(dim)
            accepted.append(
                Finding(
                    role=role,
                    dimension=dim,
                    direction=direction,
                    reasoning=str(item.get("reasoning", "")).strip(),
                    source_ids=sorted(set(ok)),
                )
            )
    return accepted, rejected


def arbitrate(
    breakdown: dict,
    findings: list[Finding],
    *,
    max_change: float = DEFAULT_MAX_CHANGE,
    threshold: float = PROCEED_THRESHOLD,
) -> dict:
    """Move each dimension score (0-1) by at most `max_change`, clamped to [0, 1].
    A dimension argued in both directions is contested and left unchanged. The new
    score is recombined exactly as scoring does, so the overall score moves by at
    most `max_change` in total (the weights sum to 1)."""
    from edge.scoring import combine_dimensions

    scores = _dimension_scores(breakdown)
    by_dim: dict[str, list[Finding]] = {}
    for f in findings:
        by_dim.setdefault(f.dimension, []).append(f)

    adjustments: list[Adjustment] = []
    contested: list[str] = []
    new_scores = dict(scores)
    for dim in WEIGHTS:
        argued = by_dim.get(dim, [])
        if not argued or scores.get(dim) is None:
            continue
        if len({f.direction for f in argued}) > 1:
            contested.append(dim)
            continue
        f = argued[0]
        before = scores[dim]
        step = max_change if f.direction == "increase" else -max_change
        after = round(min(1.0, max(0.0, before + step)), 4)
        if after == before:
            continue
        new_scores[dim] = after
        adjustments.append(
            Adjustment(
                dimension=dim,
                direction=f.direction,
                before=before,
                after=after,
                role=f.role,
                reasoning=f.reasoning,
                source_ids=f.source_ids,
            )
        )

    errors = {
        d: e["error"]
        for d, e in (breakdown or {}).items()
        if isinstance(e, dict) and e.get("error")
    }
    reasons = {
        d: e["reason"]
        for d, e in (breakdown or {}).items()
        if isinstance(e, dict) and e.get("reason")
    }
    combined = combine_dimensions(new_scores, errors=errors, reasons=reasons, threshold=threshold)
    return {
        "score": combined["score"],
        "status": combined["status"],
        "reasoning_breakdown": combined["reasoning_breakdown"],
        "adjustments": adjustments,
        "contested": contested,
    }


def _slim(value, limit: int = _CONTEXT_VALUE_LIMIT):
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "..."
    if isinstance(value, dict):
        return {k: _slim(v, limit) for k, v in value.items() if k != "claims"}
    if isinstance(value, list):
        return [_slim(v, limit) for v in value]
    return value


def debate_prompt(company: dict, client: dict, score: dict, verified_claims: list[dict]) -> str:
    """Contexts and claims come from web, news and uploaded text: wrapped as untrusted
    data. Dimension scores are computed by Python."""
    from edge.prompts import DEBATE_TASK
    from edge.untrusted import wrap

    scores = _dimension_scores(score.get("reasoning_breakdown") or {})
    table = {d: ("insufficient_evidence" if v is None else round(v, 4)) for d, v in scores.items()}
    claims = [
        {k: c.get(k) for k in ("dimension", "side", "source_id", "statement", "quote")}
        for c in verified_claims or []
    ]
    return (
        "PRINCIPAL COMPANY CONTEXT:\n"
        + wrap(
            json.dumps(_slim(company or {}), indent=1, ensure_ascii=False),
            "derived_company_context",
        )
        + "\n\nCLIENT CONTEXT:\n"
        + wrap(
            json.dumps(_slim(client or {}), indent=1, ensure_ascii=False), "derived_client_context"
        )
        + "\n\nVERIFIED CLAIMS (quotes checked against stored sources):\n"
        + wrap(json.dumps(claims, indent=1, ensure_ascii=False), "verified_claims")
        + "\n\nDIMENSION SCORES (0 to 1, computed in Python):\n"
        + json.dumps(table, indent=1)
        + "\n\n"
        + DEBATE_TASK
    )


def _system_prompt(role: str) -> str:
    from edge.prompts import ADVOCATE_SYSTEM, SKEPTIC_SYSTEM
    from edge.untrusted import UNTRUSTED_NOTICE

    base = ADVOCATE_SYSTEM if role == "advocate" else SKEPTIC_SYSTEM
    return base + "\n\n" + UNTRUSTED_NOTICE


def _label(dim: str) -> str:
    return dim.replace("target_", "").replace("_", " ").capitalize()


def _result(
    score: dict, status: str, reason: str, *, debate: bool, max_change: float, **extra
) -> ReviewResult:
    return ReviewResult(
        base_score=score.get("score"),
        reviewed_score=extra.pop("reviewed_score", score.get("score")),
        classification=extra.pop("classification"),
        adjustment_reason=reason,
        review_status=status,
        debate="on" if debate else "off",
        max_change=max_change,
        **extra,
    )


def review(
    company: dict,
    client: dict,
    score: dict,
    verified_claims: list[dict],
    *,
    ask: Ask | None = None,
    debate: bool = True,
    max_change: float = DEFAULT_MAX_CHANGE,
    threshold: float = PROCEED_THRESHOLD,
) -> ReviewResult:
    """Review a computed score. The only side effects are the two `ask` calls (the
    Advocate, then the Skeptic); with the same replies the result is always the same.

    The roles only propose findings. Findings must cite verified claims; the arbiter
    (`arbitrate`) decides the change. Any error or unparseable reply makes the review
    FAILED: it is never reported as "no adjustments"."""
    score = score or {}
    base = score.get("score")
    status = score.get("status")
    common = {"debate": debate, "max_change": max_change}

    if status == "failed":
        return _result(
            score,
            "failed",
            "Review FAILED — the score was not reviewed. Cause: scoring failed.",
            classification="review_failed",
            review_error="Scoring failed; there is no score to review.",
            **common,
        )
    if not debate:
        return _result(
            score,
            "disabled",
            "Review disabled (EDGE_REVIEW_DEBATE=off): the score was not reviewed and is "
            "unchanged.",
            classification=_classify(base, status or "scored", threshold),
            **common,
        )
    if base is None or status == INSUFFICIENT:
        return _result(
            score,
            "skipped",
            "Review skipped: the score is insufficient_evidence, so there is nothing to "
            "review. Gather more evidence first.",
            classification=_classify(base, status or INSUFFICIENT, threshold),
            **common,
        )

    def failed(cause: str) -> ReviewResult:
        cause = public_message(cause)
        return _result(
            score,
            "failed",
            f"Review FAILED — the score was not reviewed. Cause: {cause}",
            classification="review_failed",
            review_error=cause,
            **common,
        )

    if ask is None:
        return failed("No LLM is configured for the review.")

    breakdown = score.get("reasoning_breakdown") or {}
    scores = _dimension_scores(breakdown)
    verified = _verified_sources(verified_claims)
    prompt = debate_prompt(company, client, score, verified_claims)
    accepted: list[Finding] = []
    rejected: list[RejectedFinding] = []
    for role in ROLES:
        try:
            reply = ask(role, _system_prompt(role), prompt)
        except Exception as e:
            return failed(f"{role.capitalize()}: {type(e).__name__}: {e}")
        parsed = extract_json_block(reply if isinstance(reply, str) else "")
        if not isinstance(parsed, dict) or not isinstance(parsed.get("findings"), list):
            return failed(f"{role.capitalize()} returned no parseable findings JSON.")
        ok, bad = check_findings(role, parsed["findings"], scores, verified)
        accepted += ok
        rejected += bad

    outcome = arbitrate(breakdown, accepted, max_change=max_change, threshold=threshold)
    adjustments = outcome["adjustments"]
    if adjustments:
        reviewed_score = outcome["score"]
        reviewed_status = outcome["status"]
        parts = [
            f"{_label(a.dimension)} {'raised' if a.direction == 'increase' else 'lowered'} "
            f"{a.before:.2f} → {a.after:.2f} ({a.role}: {a.reasoning})"
            for a in adjustments
        ]
        reason = "Review completed. " + " ".join(parts)
    else:
        reviewed_score, reviewed_status = base, status or "scored"
        reason = "Review completed: no finding was accepted; the score is unchanged."
    if outcome["contested"]:
        reason += (
            " Contested (argued both ways, unchanged): "
            + ", ".join(_label(d) for d in outcome["contested"])
            + "."
        )
    if rejected:
        reason += f" {len(rejected)} finding(s) rejected (see 'rejected')."

    return _result(
        score,
        "completed",
        reason,
        reviewed_score=reviewed_score,
        classification=_classify(reviewed_score, reviewed_status, threshold),
        reviewed_dimensions=sorted(a.dimension for a in adjustments),
        adjustments=adjustments,
        contested=outcome["contested"],
        accepted=accepted,
        rejected=rejected,
        reviewed_breakdown=outcome["reasoning_breakdown"],
        **common,
    )
