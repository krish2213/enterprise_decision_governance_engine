import asyncio
import json
import os
from typing import Any, Dict, Optional, Type

from autogen_agentchat.agents import AssistantAgent
from autogen_agentchat.conditions import MaxMessageTermination
from autogen_agentchat.teams import RoundRobinGroupChat
from autogen_core.models import ModelInfo
from autogen_ext.models.openai import OpenAIChatCompletionClient
from crewai.tools import BaseTool
from pydantic import BaseModel

from edge.prompts import REVIEWER_TASK  # noqa: E402

# ── Helpers ───────────────────────────────────────────────────────────────────
# Deterministic logic lives in edge.review; re-exported here under the v1 names.
from edge.review import (  # noqa: E402
    apply_deterministic_rescore,
    extract_json_block,
    finalize_review,
    normalise_breakdown,
    parse_findings,
)
from edge.untrusted import UNTRUSTED_NOTICE, wrap  # noqa: E402
from model_schemas import AgentResponse

_normalise_breakdown = normalise_breakdown

__all__ = [
    "CompatibilityDebateEngine",
    "apply_deterministic_rescore",
    "extract_json_block",
    "_normalise_breakdown",
]


def _slim_context(ctx: Dict[str, Any], max_val_len: int = 150) -> Dict[str, Any]:
    """Truncate long string values to avoid token overflow."""
    slimmed = {}
    for k, v in ctx.items():
        if isinstance(v, str) and len(v) > max_val_len:
            slimmed[k] = v[:max_val_len] + "..."
        elif isinstance(v, dict):
            slimmed[k] = _slim_context(v, max_val_len)
        else:
            slimmed[k] = v
    return slimmed


# ── Reviewer prompts ──────────────────────────────────────────────────────────
REVIEWER_SYSTEM = (
    "You are a senior B2B deal governance analyst. Your role is to identify if the "
    "compatibility score is wrong in a way that changes the commercial decision.\n\n"
    "Accuracy and Neutrality. Do not hunt for 'wins' or 'risks'—identify gaps.\n\n"
    "AVAILABLE DIMENSIONS (Max Weights):\n"
    "- target_priority_demands (0.4)\n"
    "- target_size_fit (0.2)\n"
    "- target_financial_stability (0.1)\n"
    "- target_regulatory_constraints (0.1)\n"
    "- target_risk_profile (0.1)\n"
    "- target_long_term_potential (0.1)\n\n"
    "RULES:\n"
    "1. ONLY flag a dimension if the context contains clear evidence of a mismatch.\n"
    "2. If the score is already accurate, return an empty findings list.\n"
    "3. Use 'increase' when the evidence shows the dimension is scored too low.\n"
    "4. Use 'decrease' when the evidence shows the dimension is scored too high.\n"
    "5. At most three findings. Dimensions marked insufficient_evidence cannot be "
    "adjusted; do not flag them.\n"
    "6. Write one sentence per finding naming the evidence that supports it.\n"
    "7. Never mention internal weights or arithmetic.\n\n"
    'OUTPUT JSON ONLY: { "findings": [ { "dimension": "...", "direction": "...", "reasoning": "..." } ] }'
    + "\n\n"
    + UNTRUSTED_NOTICE
)


def reviewer_task_prompt(company: dict, client: dict, score: dict) -> str:
    """Contexts were written by LLMs from web/news/upload text, so they are wrapped
    as untrusted data. The score state is computed by Python."""
    return (
        "COMPANY CONTEXT:\n"
        + wrap(json.dumps(company, indent=2), "derived_company_context")
        + "\n\nCLIENT CONTEXT:\n"
        + wrap(json.dumps(client, indent=2), "derived_client_context")
        + "\n\nCURRENT SCORE STATE (computed in Python):\n"
        + json.dumps(score, indent=2)
        + "\n\n"
        + REVIEWER_TASK
    )


# ── Pydantic input schema ─────────────────────────────────────────────────────


class AutoGenReviewInput(BaseModel):
    company_context: Dict[str, Any]
    client_context: Dict[str, Any]
    score_json: Dict[str, Any]


# ── Main tool ─────────────────────────────────────────────────────────────────


class CompatibilityDebateEngine(BaseTool):
    name: str = "CompatibilityDebateEngine"
    description: str = (
        "AutoGen-based semantic review and deterministic rescore of a "
        "CompatibilityResult using a Reviewer agent + Python rescoring."
    )
    args_schema: Type[BaseModel] = AutoGenReviewInput
    # Authoritative result of the last call, read by the pipeline directly so an
    # agent cannot paraphrase a failed review into a successful one.
    last_result: Optional[Dict[str, Any]] = None
    # Score recomputed in Python by the pipeline; used instead of whatever score
    # dict the auditor agent passes in, so the review starts from the real score.
    authoritative_score: Optional[Dict[str, Any]] = None
    # Run whose usage table receives the reviewer's call count.
    run_id: Optional[str] = None

    def _run(self, company_context, client_context, score_json):
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import concurrent.futures

                with concurrent.futures.ThreadPoolExecutor() as pool:
                    future = pool.submit(
                        asyncio.run,
                        self._run_autogen_logic(company_context, client_context, score_json),
                    )
                    return future.result()
            else:
                return loop.run_until_complete(
                    self._run_autogen_logic(company_context, client_context, score_json)
                )
        except RuntimeError:
            return asyncio.run(self._run_autogen_logic(company_context, client_context, score_json))

    async def _run_autogen_logic(self, company_ctx, client_ctx, score_state):

        # ── Slim inputs ───────────────────────────────────────────────────────
        if self.authoritative_score is not None:
            score_state = self.authoritative_score
        slim_company = _slim_context(company_ctx)
        slim_client = _slim_context(client_ctx)

        base_score = score_state.get("score", score_state.get("final_score"))
        scoring_status = score_state.get("status", "scored")

        # Normalise breakdown to flat floats immediately — before passing to
        # the reviewer or to apply_deterministic_rescore. This prevents the
        # "unsupported operand type(s) for +: 'dict' and 'float'" crash that
        # occurs when the scorer returns nested dicts per dimension.
        raw_breakdown = score_state.get("reasoning_breakdown", {})
        breakdown = _normalise_breakdown(raw_breakdown)

        slim_score = {
            "score": base_score,
            "proceed": score_state.get("proceed", False),
            "reasoning_breakdown": breakdown,  # flat floats — safe for reviewer & arithmetic
            "decision_note": score_state.get("decision_note", ""),
        }

        texts: list = []
        reviewer_calls = 0
        error: Optional[BaseException] = None
        try:
            team, task_prompt = self._build_team(slim_company, slim_client, slim_score)
            async for result in team.run_stream(task=task_prompt):
                if hasattr(result, "messages") and result.messages:
                    texts.extend(getattr(m, "content", "") or "" for m in result.messages)
                    reviewer_calls = sum(
                        1 for m in result.messages if getattr(m, "source", "") == "Reviewer"
                    )
                elif hasattr(result, "content") and result.content:
                    texts.append(result.content)
        except Exception as e:
            from error_handler import log_error

            log_error("autogen_debate", "CompatibilityDebateEngine", e)
            error = e

        self._record_usage(reviewer_calls if error is None else max(reviewer_calls, 1))
        findings, parsed_any = parse_findings(
            [t for t in texts if isinstance(t, str)], set(breakdown)
        )
        review = finalize_review(
            base_score,
            raw_breakdown,
            findings,
            parsed_any=parsed_any,
            error=error,
            scoring_status=scoring_status,
        )
        self.last_result = review
        print(
            f"[review] status={review['review_status']} base={base_score} "
            f"reviewed={review['reviewed_score']} classification={review['classification']}"
        )
        return AgentResponse(**review).model_dump()

    def _record_usage(self, calls: int) -> None:
        """Count reviewer LLM calls (Groq, legacy) in the run's usage table."""
        if not self.run_id or calls <= 0:
            return
        try:
            from edge.repository import get_repository

            get_repository().record_usage(self.run_id, "groq", "reviewer", "llm", calls, False)
        except Exception as e:
            from error_handler import log_error

            log_error("usage", "CompatibilityDebateEngine", e, {"run_id": self.run_id})

    def _build_team(self, slim_company, slim_client, slim_score):
        model_client = OpenAIChatCompletionClient(
            model="llama-3.1-8b-instant",
            api_key=os.getenv("GROQ_API_KEY"),
            # Lowers variance on Groq but does not make output repeatable; nothing
            # relies on that: the rescore is applied in Python (edge.review).
            temperature=0.0,
            base_url="https://api.groq.com/openai/v1",
            model_info=ModelInfo(
                vision=False,
                function_calling=True,
                json_output=True,
                family="llama",
                structured_output=True,
            ),
        )

        # ── Reviewer agent (semantic judgment only) ───────────────────────────
        reviewer = AssistantAgent(
            name="Reviewer",
            model_client=model_client,
            system_message=REVIEWER_SYSTEM,
        )

        # NOTE: Scorer agent removed. Arithmetic rescoring is handled
        # deterministically in Python — small LLMs are unreliable for arithmetic.

        termination = MaxMessageTermination(max_messages=4)
        team = RoundRobinGroupChat(
            participants=[reviewer],
            termination_condition=termination,
        )

        return team, reviewer_task_prompt(slim_company, slim_client, slim_score)
