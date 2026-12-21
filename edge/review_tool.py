"""The auditor agent's review tool. It calls `edge.review.review()` on inputs the
pipeline sets from code (the recomputed score, its verified claims and the parsed
contexts); whatever the agent passes is ignored. The pipeline reads `last_result`,
never the agent's text."""

from __future__ import annotations

import json
from typing import Any

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from edge.review import DEFAULT_MAX_CHANGE, review


class ReviewToolInput(BaseModel):
    request: str = Field(
        default="review",
        description="Optional. The tool reviews the current run's score; inputs come from the pipeline.",
    )


class CompatibilityDebateEngine(BaseTool):
    name: str = "CompatibilityDebateEngine"
    description: str = (
        "Reviews the current run's compatibility score: an Advocate and a Skeptic argue "
        "from verified claims, and a deterministic arbiter applies a bounded change. "
        "Takes no inputs; call it once and return its output."
    )
    args_schema: type[BaseModel] = ReviewToolInput

    # Set by the pipeline before the crew runs (never by the agent).
    score: dict | None = None
    company_context: dict = Field(default_factory=dict)
    client_context: dict = Field(default_factory=dict)
    ask: Any = None  # (role, system, user) -> reply text, through the LLM budget
    debate: bool = True
    max_change: float = DEFAULT_MAX_CHANGE

    # Authoritative result of the last call, read by the pipeline.
    last_result: dict | None = None

    def _run(self, request: str = "review", **_ignored) -> str:
        score = self.score or {"score": None, "status": "failed"}
        verified = (score.get("evidence") or {}).get("verified_claims") or []
        try:
            result = review(
                self.company_context,
                self.client_context,
                score,
                verified,
                ask=self.ask,
                debate=self.debate,
                max_change=self.max_change,
            ).model_dump()
        except Exception as e:  # a bug in review() must still read as a failed review
            from edge.errors import public_message
            from error_handler import log_error

            log_error("review", "CompatibilityDebateEngine", e)
            cause = public_message(f"{type(e).__name__}: {e}")
            result = {
                "base_score": score.get("score"),
                "reviewed_score": score.get("score"),
                "classification": "review_failed",
                "adjustment_reason": f"Review FAILED — the score was not reviewed. Cause: {cause}",
                "reviewed_dimensions": [],
                "review_status": "failed",
                "review_error": cause,
            }
        self.last_result = result
        summary = {
            k: result.get(k)
            for k in (
                "base_score",
                "reviewed_score",
                "classification",
                "adjustment_reason",
                "reviewed_dimensions",
                "review_status",
                "review_error",
            )
        }
        return json.dumps(summary, ensure_ascii=False)
