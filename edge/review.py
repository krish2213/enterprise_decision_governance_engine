"""The review step (decision 0012, E2 step 6):
`review(matrix, outcome, sources, decide_with, ask=...) -> ReviewResult`.

The Advocate and the Skeptic (LLM roles, called through `ask`) only propose challenges to
the need matrix and the outcome's checks; everything that decides the result is
deterministic Python here. A challenge counts only when it cites a verified opposing quote
(source_id and sentence numbers; code copies the text). An accepted challenge marks its
item disputed, and the outcome is decided again with it (`decide_with`): a disputed item
cannot count towards Pursue or prove a deal-breaker. No agent framework is imported.

A role error, or a reply without a parseable challenge list, is a FAILED review: never
reported as "no change".
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, Field

from edge.evidence import QUOTE_JOIN, cited_quote
from edge.failures import failure_of, mark, plain_text

ROLES = ("advocate", "skeptic")
MAX_CHALLENGES_PER_ROLE = 3
DEAL_BREAKERS = ("size", "regulation", "distress")

Ask = Callable[[str, str, str], str]  # (role, system prompt, user prompt) -> reply text


class Challenge(BaseModel):
    role: str
    item: str
    reason: str
    source_id: str
    sentences: list[int]
    quote: str = ""
    quote_parts: list[str] = Field(default_factory=list)


class RejectedChallenge(BaseModel):
    role: str
    item: str
    reason: str


class UnreadableReview(RuntimeError):
    """A role's reply held no challenge list."""

    fail_key = "ai_unreadable"


class ReviewResult(BaseModel):
    # completed: both roles answered | disabled: EDGE_REVIEW_DEBATE=off | skipped: nothing
    # to challenge | failed: the review did not run to the end
    review_status: Literal["completed", "disabled", "skipped", "failed"]
    review_error: str | None = None
    debate: Literal["on", "off"]
    summary: str
    accepted: list[Challenge] = Field(default_factory=list)
    rejected: list[RejectedChallenge] = Field(default_factory=list)
    disputed: list[str] = Field(default_factory=list)
    outcome_before: str | None = None
    rule_before: int | None = None
    # None when the review failed: the outcome was not reviewed.
    outcome_after: str | None = None
    rule_after: int | None = None
    # Why a failed review failed: the exception, for the caller only, never stored.
    cause: Any = Field(default=None, exclude=True)


def extract_json_block(text: str):
    """A JSON object from text, with markdown fences stripped; None if there is none."""
    if not text:
        return None
    text = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


def challengeable(matrix: dict, outcome: dict) -> dict[str, set[str]]:
    """Which items each role may challenge. The Advocate argues against findings that
    count against the lead (a None, Partial or Unknown label; a proven deal-breaker);
    the Skeptic against findings that count for it (a Direct or Partial label; a timing
    signal in the window; a deal-breaker check that came out clear or found nothing).
    Supplier requirements too: the Advocate may challenge one found not met, the Skeptic
    one found met. A disputed requirement is unresolved (Qualify Further at most), so
    either way an accepted challenge can only make the outcome more cautious."""
    status = {r.get("id"): r.get("status") for r in matrix.get("requirements") or []}
    labels = {n.get("id"): (n.get("match") or {}).get("label") for n in matrix.get("needs") or []}
    checks = (outcome or {}).get("deal_breakers") or {}
    signals = (matrix.get("timing") or {}).get("signals") or []
    return {
        "advocate": {i for i, lbl in labels.items() if lbl in ("None", "Partial", "Unknown")}
        | {k for k in DEAL_BREAKERS if (checks.get(k) or {}).get("status") == "proven"}
        | {i for i, st in status.items() if st == "not_met"},
        "skeptic": {i for i, lbl in labels.items() if lbl in ("Direct", "Partial")}
        | {f"timing:{i}" for i, s in enumerate(signals) if s.get("within_window")}
        | {
            k
            for k in DEAL_BREAKERS
            if (checks.get(k) or {}).get("status") in ("clear", "not_found")
        }
        | {i for i, st in status.items() if st == "met"},
    }


def _resolve(source_id: str, sources: dict[str, str]) -> str:
    """A source cited by kind alone ("principal_doc") means that kind's only source."""
    if source_id in sources or ":" in source_id:
        return source_id
    same = [sid for sid in sources if sid.split(":", 1)[0] == source_id]
    return same[0] if len(same) == 1 else source_id


def check_challenges(
    role: str, raw: list, targets: dict[str, set[str]], sources: dict[str, str]
) -> tuple[list[Challenge], list[RejectedChallenge]]:
    """Keep challenges to an item this role may challenge, with a reason and a verified
    quote; at most MAX_CHALLENGES_PER_ROLE, one per item."""
    every = targets["advocate"] | targets["skeptic"]
    accepted: list[Challenge] = []
    rejected: list[RejectedChallenge] = []
    for c in raw:
        if not isinstance(c, dict):
            rejected.append(RejectedChallenge(role=role, item="", reason="not_an_object"))
            continue
        item = str(c.get("item", "")).strip()
        source_id = _resolve(str(c.get("source_id", "")).strip(), sources)
        sentences = c.get("sentences") if isinstance(c.get("sentences"), list) else []
        reason, parts = None, None
        if item not in every and item not in DEAL_BREAKERS:
            reason = "unknown_item"
        elif item not in targets[role]:
            reason = "not_challengeable"
        elif any(a.item == item for a in accepted):
            reason = "duplicate"
        elif len(accepted) >= MAX_CHALLENGES_PER_ROLE:
            reason = "over_limit"
        elif not str(c.get("reason", "")).strip():
            reason = "missing_reason"
        elif source_id not in sources:
            reason = "unknown_source"
        else:
            try:
                parts, reason = cited_quote(sources[source_id], [int(n) for n in sentences])
            except (TypeError, ValueError):
                reason = "unknown_sentence"
        if reason:
            rejected.append(RejectedChallenge(role=role, item=item, reason=reason))
            continue
        accepted.append(
            Challenge(
                role=role,
                item=item,
                reason=str(c["reason"]).strip(),
                source_id=source_id,
                sentences=[int(n) for n in sentences],
                quote=QUOTE_JOIN.join(parts),
                quote_parts=parts,
            )
        )
    return accepted, rejected


def _items_for_prompt(matrix: dict, outcome: dict) -> dict:
    needs = [
        {
            "item": n.get("id"),
            "need": n.get("statement"),
            "kind": n.get("kind"),
            "label": (n.get("match") or {}).get("label"),
            "label_reason": (n.get("match") or {}).get("reason"),
            "need_quote": n.get("quote"),
            "service_quote": QUOTE_JOIN.join(
                (n.get("match") or {}).get("service_quote_parts") or []
            ),
        }
        for n in matrix.get("needs") or []
    ]
    timing = [
        {"item": f"timing:{i}", "signal": s.get("statement"), "date": s.get("date")}
        for i, s in enumerate((matrix.get("timing") or {}).get("signals") or [])
    ]
    checks = [
        {"item": k, **{f: v for f, v in c.items() if f in ("status", "figure", "minimum", "quote")}}
        for k, c in ((outcome or {}).get("deal_breakers") or {}).items()
    ]
    requirements = [
        {
            "item": r.get("id"),
            "requirement": r.get("statement"),
            "standard": r.get("standard"),
            "level": r.get("level"),
            "status": r.get("status"),
            "requirement_quote": r.get("quote"),
            "seller_quote": QUOTE_JOIN.join(r.get("credential_quote_parts") or []),
        }
        for r in matrix.get("requirements") or []
    ]
    return {
        "needs": needs,
        "supplier_requirements": requirements,
        "timing_signals": timing,
        "deal_breaker_checks": checks,
    }


def review_prompt(matrix: dict, outcome: dict, sources: dict[str, str], targets: set[str]) -> str:
    """Every source as numbered sentences inside the untrusted-data delimiters, the items
    (written from those sources, so also wrapped) and the items this role may challenge."""
    from edge.prompts import REVIEW_TASK
    from edge.sentences import number_sentences
    from edge.untrusted import wrap

    blocks = [
        wrap(number_sentences(text), sid.split(":", 1)[0], sid)
        for sid, text in sorted(sources.items())
    ]
    items = json.dumps(_items_for_prompt(matrix, outcome), indent=1, ensure_ascii=False)
    return (
        "SOURCES (numbered sentences; cite source_id and sentence numbers):\n"
        + "\n".join(blocks)
        + "\n\nFINDINGS UNDER REVIEW:\n"
        + wrap(items, "derived_findings")
        + "\n\nITEMS YOU MAY CHALLENGE: "
        + ", ".join(sorted(targets))
        + "\n\n"
        + REVIEW_TASK
    )


def _system_prompt(role: str) -> str:
    from edge.prompts import ADVOCATE_SYSTEM, SKEPTIC_SYSTEM
    from edge.untrusted import UNTRUSTED_NOTICE

    return (ADVOCATE_SYSTEM if role == "advocate" else SKEPTIC_SYSTEM) + "\n\n" + UNTRUSTED_NOTICE


def review(
    matrix: dict,
    outcome: dict,
    sources: dict[str, str],
    decide_with: Callable[[set[str]], dict],
    *,
    ask: Ask | None = None,
    debate: bool = True,
) -> ReviewResult:
    """Review the outcome. The only side effects are the two `ask` calls (the Advocate,
    then the Skeptic); with the same replies the result is always the same."""
    matrix, outcome, sources = matrix or {}, outcome or {}, sources or {}
    before = {"outcome_before": outcome.get("outcome"), "rule_before": outcome.get("rule")}
    unchanged = {"outcome_after": outcome.get("outcome"), "rule_after": outcome.get("rule")}
    targets = challengeable(matrix, outcome)

    if not debate:
        return ReviewResult(
            review_status="disabled",
            debate="off",
            summary="Review disabled (EDGE_REVIEW_DEBATE=off): the outcome was not reviewed.",
            **before,
            **unchanged,
        )
    if not (targets["advocate"] or targets["skeptic"]):
        return ReviewResult(
            review_status="skipped",
            debate="on",
            summary="Review skipped: no need label, timing signal or deal-breaker finding to challenge.",
            **before,
            **unchanged,
        )

    def failed(cause: Exception, role: str | None = None) -> ReviewResult:
        # The real cause keeps its reason (a daily limit stays one); anything else is the
        # review's own failure.
        mark(cause, key=failure_of(cause).key or "review_failed", agent=role)
        text = plain_text(failure_of(cause).key)
        return ReviewResult(
            review_status="failed",
            review_error=text,
            debate="on",
            summary=f"Review FAILED: the outcome was not reviewed. {text}",
            cause=cause,
            **before,
        )

    if ask is None:
        return failed(RuntimeError("No LLM is configured for the review."))

    accepted: list[Challenge] = []
    rejected: list[RejectedChallenge] = []
    for role in ROLES:
        prompt = review_prompt(matrix, outcome, sources, targets[role])
        try:
            reply = ask(role, _system_prompt(role), prompt)
        except Exception as e:
            return failed(e, role)
        parsed = extract_json_block(reply if isinstance(reply, str) else "")
        if not isinstance(parsed, dict) or not isinstance(parsed.get("challenges"), list):
            exc = UnreadableReview(f"{role.capitalize()} returned no parseable challenges JSON.")
            return failed(exc, role)
        ok, bad = check_challenges(role, parsed["challenges"], targets, sources)
        accepted += ok
        rejected += bad

    disputed = sorted({c.item for c in accepted})
    after = decide_with(set(disputed)) if disputed else outcome
    if accepted:
        summary = "Review completed. Disputed: " + "; ".join(
            f"{c.item} ({c.role}: {c.reason})" for c in accepted
        )
    else:
        summary = (
            "Review completed: no challenge cited a verified opposing quote; nothing is disputed."
        )
    if after.get("outcome") != outcome.get("outcome"):
        summary += f" Outcome {outcome.get('outcome')} -> {after.get('outcome')}."
    if rejected:
        summary += f" {len(rejected)} challenge(s) rejected (see 'rejected')."
    return ReviewResult(
        review_status="completed",
        debate="on",
        summary=summary,
        accepted=accepted,
        rejected=rejected,
        disputed=disputed,
        outcome_after=after.get("outcome"),
        rule_after=after.get("rule"),
        **before,
    )
