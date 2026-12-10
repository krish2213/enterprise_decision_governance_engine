"""Evidence verification: each claim must carry a source_id and an exact quote, and
the quote must be a substring of the stored source text after normalising
whitespace, case and unicode (NFKC). Deterministic; no LLM call, no dependency.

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
    source_id: str = Field(description="source_id of the text the quote is copied from")
    quote: str = Field(description="Exact words copied from that source")


def normalise_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    return _WS.sub(" ", text.casefold()).strip()


@dataclass
class DroppedClaim:
    claim: Claim
    reason: str  # missing_quote | unknown_source | quote_not_in_source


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


def verify_claims(claims: list[Claim], sources: dict[str, str]) -> VerificationResult:
    normalised = {sid: normalise_text(text) for sid, text in sources.items()}
    result = VerificationResult()
    for c in claims:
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
