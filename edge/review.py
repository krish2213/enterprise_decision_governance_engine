"""Deterministic parts of the review step (no LLM, no framework imports).

The reviewer LLM only proposes findings (dimension, direction, reason). Python applies
a bounded change per dimension. A reviewer error, or output with no parseable
findings, is a FAILED review — never reported as "no adjustments".
"""

from __future__ import annotations

import json
from collections.abc import Iterable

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
