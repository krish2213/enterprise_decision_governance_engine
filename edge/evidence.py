"""Evidence verification. Deterministic; no LLM call, no dependency.

A claim cites a source_id and either sentence numbers (decision 0012: the agent saw the
source as numbered sentences, and code copies the cited text, so the stored quote is
an exact slice of the source) or, in the older shape, a quote that must be a substring
of the source after normalising whitespace, case and unicode (NFKC). A claim may be
limited to a fixed list of dimensions; anything else is dropped with its reason.

This proves the quote exists in the source. It does NOT prove the quote supports
the claim.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

_WS = re.compile(r"\s+")


class Claim(BaseModel):
    dimension: str = Field(
        description="Scoring dimension this claim supports, e.g. target_size_fit"
    )
    side: Literal["principal", "client"] = Field(description="Which company the claim is about")
    statement: str = Field(description="The factual claim, in your own words")
    source_id: str = Field(description="source_id of the text the claim comes from")
    sentences: list[int] = Field(
        default_factory=list,
        description="Numbers [n] of the 1 to 3 adjacent sentences in that source that state "
        "the fact; the system copies their text",
    )
    quote: str = Field(
        default="", description="Filled by the system from the cited sentences; leave empty"
    )
    quote_parts: list[str] = Field(
        default_factory=list,
        description="Filled by the system: one exact slice per cited sentence, or per run "
        "of adjacent cited sentences; leave empty",
    )


def normalise_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    return _WS.sub(" ", text.casefold()).strip()


@dataclass
class DroppedClaim:
    claim: Claim
    # unknown_dimension | unknown_source | unknown_sentence | too_many_sentences
    # | missing_quote | quote_not_in_source
    reason: str


@dataclass
class VerificationResult:
    verified: list[Claim] = field(default_factory=list)
    dropped: list[DroppedClaim] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.verified) + len(self.dropped)

    @property
    def failure_rate(self) -> float | None:
        return None if self.total == 0 else round(len(self.dropped) / self.total, 4)

    def has_verified(self, dimension: str, side: str) -> bool:
        return any(c.dimension == dimension and c.side == side for c in self.verified)

    def summary(self) -> dict:
        return {
            "total": self.total,
            "verified": len(self.verified),
            "dropped": len(self.dropped),
            "failure_rate": self.failure_rate,
            "verified_claims": [c.model_dump() for c in self.verified],
            "dropped_claims": [d.claim.model_dump() | {"reason": d.reason} for d in self.dropped],
            "note": "Verification proves a quote exists in its source, not that it supports the claim.",
        }


MAX_SENTENCES = 3  # a claim cites at most this many sentences
QUOTE_JOIN = " \u2026 "  # between separate parts of one quote; each part is exact


def cited_quote(text: str, numbers: list[int]) -> tuple[list[str] | None, str | None]:
    """(parts, None) with the cited sentences copied from `text`, or (None, reason).
    Adjacent sentences give one part, an exact slice (spaces kept as in the source);
    sentences that are not adjacent stay separate parts, so unrelated sentences are never
    presented as one quote. The joined `quote` (QUOTE_JOIN between parts) is a summary
    only; the parts are what the Review screen shows."""
    from edge.sentences import sentence_spans

    spans = sentence_spans(text)
    wanted = sorted(set(numbers))
    if not wanted or wanted[0] < 1 or wanted[-1] > len(spans):
        return None, "unknown_sentence"
    if len(wanted) > MAX_SENTENCES:
        return None, "too_many_sentences"
    runs: list[list[int]] = []
    for n in wanted:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    return [text[spans[r[0] - 1][0] : spans[r[-1] - 1][1]] for r in runs], None


def verify_claims(
    claims: list[Claim], sources: dict[str, str], dimensions: set[str] | None = None
) -> VerificationResult:
    normalised = {sid: normalise_text(text) for sid, text in sources.items()}
    result = VerificationResult()
    for c in claims:
        if dimensions is not None and c.dimension not in dimensions:
            result.dropped.append(DroppedClaim(c, "unknown_dimension"))
            continue
        if c.sentences:
            if c.source_id not in sources:
                result.dropped.append(DroppedClaim(c, "unknown_source"))
                continue
            parts, reason = cited_quote(sources[c.source_id], c.sentences)
            if reason:
                result.dropped.append(DroppedClaim(c, reason))
            else:
                update = {"quote": QUOTE_JOIN.join(parts), "quote_parts": parts}
                result.verified.append(c.model_copy(update=update))
            continue
        quote = normalise_text(c.quote)
        if not quote:
            result.dropped.append(DroppedClaim(c, "missing_quote"))
        elif c.source_id not in normalised:
            result.dropped.append(DroppedClaim(c, "unknown_source"))
        elif quote not in normalised[c.source_id]:
            result.dropped.append(DroppedClaim(c, "quote_not_in_source"))
        else:
            result.verified.append(c)
    return result
