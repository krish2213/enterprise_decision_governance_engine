import os
import json
from typing import Dict, Any, Type, List
from pydantic import BaseModel, Field
import asyncio
from crewai.tools import BaseTool
from autogen_core.models import ModelInfo
from autogen_agentchat.agents import AssistantAgent
from autogen_agentchat.teams import RoundRobinGroupChat
from autogen_agentchat.conditions import MaxMessageTermination
from autogen_ext.models.openai import OpenAIChatCompletionClient
from model_schemas import AgentResponse


# ── Helpers ───────────────────────────────────────────────────────────────────

def extract_json_block(text: str):
    """Extract JSON from text, stripping markdown fences if present."""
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
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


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


def _to_float(v) -> float:
    """
    Normalise a breakdown value to a plain float.
    The scorer returns nested dicts like:
      {"weighted_score": 0.0707, "weight": 0.1, "cosine_similarity": 0.7073}
    This helper extracts the numeric score regardless of format.
    """
    if isinstance(v, dict):
        return float(v.get("weighted_score", v.get("score", 0.0)))
    return float(v)


def _normalise_breakdown(breakdown: Dict[str, Any]) -> Dict[str, float]:
    """Flatten a reasoning_breakdown dict to plain {dim: float} values."""
    return {k: _to_float(v) for k, v in breakdown.items()}


def apply_deterministic_rescore(
    base_breakdown: Dict[str, Any],
    findings: List[tuple],
    threshold: float = 0.6,
) -> Dict[str, Any]:
    """
    Applies deterministic rescoring based on Reviewer findings.
    Normalises nested-dict breakdown values to floats before arithmetic.
    Clamps each dimension to its defined max weight.
    """
    MAX_WEIGHTS = {
        "target_priority_demands": 0.4,
        "target_size_fit": 0.2,
        "target_financial_stability": 0.1,
        "target_regulatory_constraints": 0.1,
        "target_risk_profile": 0.1,
        "target_long_term_potential": 0.1,
    }

    ADJUSTMENT = 0.10

    # Normalise to flat floats — fixes "unsupported operand type(s) for +: 'dict' and 'float'"
    new_breakdown: Dict[str, float] = _normalise_breakdown(base_breakdown)

    seen_dims: set = set()

    for dim, direction, _ in findings:
        if dim not in MAX_WEIGHTS or dim in seen_dims:
            continue

        seen_dims.add(dim)
        limit = MAX_WEIGHTS[dim]
        current_val = new_breakdown.get(dim, 0.0)

        if direction == "increase":
            new_breakdown[dim] = round(min(limit, current_val + ADJUSTMENT), 3)
        elif direction == "decrease":
            new_breakdown[dim] = round(max(0.0, current_val - ADJUSTMENT), 3)

    # Safety clamp: ensure no dimension exceeds its max weight
    for dim, weight in MAX_WEIGHTS.items():
        if dim in new_breakdown:
            new_breakdown[dim] = min(new_breakdown[dim], weight)

    new_score = round(sum(new_breakdown.values()), 3)

    return {
        "score": new_score,
        "proceed": new_score >= threshold,
        "reasoning_breakdown": new_breakdown,
        "reviewed_dimensions": list(seen_dims),
    }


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

    def _run(self, company_context, client_context, score_json):
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as pool:
                    future = pool.submit(
                        asyncio.run,
                        self._run_autogen_logic(company_context, client_context, score_json)
                    )
                    return future.result()
            else:
                return loop.run_until_complete(
                    self._run_autogen_logic(company_context, client_context, score_json)
                )
        except RuntimeError:
            return asyncio.run(
                self._run_autogen_logic(company_context, client_context, score_json)
            )

    async def _run_autogen_logic(self, company_ctx, client_ctx, score_state):

        # ── Slim inputs ───────────────────────────────────────────────────────
        slim_company = _slim_context(company_ctx)
        slim_client  = _slim_context(client_ctx)

        base_score = score_state.get("score", score_state.get("final_score", 0.0))

        # Normalise breakdown to flat floats immediately — before passing to
        # the reviewer or to apply_deterministic_rescore. This prevents the
        # "unsupported operand type(s) for +: 'dict' and 'float'" crash that
        # occurs when the scorer returns nested dicts per dimension.
        raw_breakdown = score_state.get("reasoning_breakdown", {})
        breakdown = _normalise_breakdown(raw_breakdown)

        slim_score = {
            "score":               base_score,
            "proceed":             score_state.get("proceed", False),
            "reasoning_breakdown": breakdown,   # flat floats — safe for reviewer & arithmetic
            "decision_note":       score_state.get("decision_note", ""),
        }

        # ── Model client ──────────────────────────────────────────────────────
        model_client = OpenAIChatCompletionClient(
            model="llama-3.1-8b-instant",
            api_key=os.getenv("GROQ_API_KEY"),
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
            system_message=(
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
                "3. Use 'increase' when the client's scale or revenue represents a massive "
                "   opportunity that the principal's minimum engagement criteria supports.\n"
                "4. Use 'decrease' when there is a critical service failure risk (e.g., regulatory mismatch).\n"
                "5. MAXIMUM THREE FINDINGS. If the initial score is a total mismatch (e.g., a massive "
                "   client given 0.0 fit or a poor match given maximum fit score), flag all relevant dimensions to correct the oversight.\n"
                "6. Write ONE sentence explaining the commercial reason to the sales lead. Be direct.\n"
                "7. Never mention internal weights or arithmetic.\n\n"

                "OUTPUT JSON ONLY: { \"findings\": [ { \"dimension\": \"...\", \"direction\": \"...\", \"reasoning\": \"...\" } ] }"
            ),
        )

        # NOTE: Scorer agent removed. Arithmetic rescoring is handled
        # deterministically in Python — small LLMs are unreliable for arithmetic.

        termination = MaxMessageTermination(max_messages=4)
        team = RoundRobinGroupChat(
            participants=[reviewer],
            termination_condition=termination,
        )

        task_prompt = (
            f"COMPANY CONTEXT:\n{json.dumps(slim_company, indent=2)}\n\n"
            f"CLIENT CONTEXT:\n{json.dumps(slim_client, indent=2)}\n\n"
            f"CURRENT SCORE STATE:\n{json.dumps(slim_score, indent=2)}\n\n"
            "Does the current score reflect the massive scale opportunity here? "
            "Identify if any dimension is underweighted given the client's high revenue and growth potential. "
            "If not, return empty findings. Output JSON only."
        )

        # ── Collect reviewer findings ─────────────────────────────────────────
        reviewer_findings: List[tuple] = []   # (dim, direction, reasoning)
        seen_finding_keys: set = set()         # (dim, direction) — dedup guard

        try:
            async for result in team.run_stream(task=task_prompt):

                # Branch 1: TaskResult with .messages list
                if hasattr(result, "messages") and result.messages:
                    for msg in result.messages:
                        msg_content = getattr(msg, "content", "")
                        if not msg_content:
                            continue
                        parsed = extract_json_block(msg_content)
                        if not parsed:
                            continue
                        if "findings" in parsed:
                            for f in parsed["findings"]:
                                dim       = f.get("dimension", "").strip()
                                direction = f.get("direction", "").strip()
                                reasoning = f.get("reasoning", "").strip()
                                key = (dim, direction)
                                if dim and dim in breakdown and key not in seen_finding_keys:
                                    seen_finding_keys.add(key)
                                    reviewer_findings.append((dim, direction, reasoning))
                    continue  # skip elif branch to avoid double-parsing

                # Branch 2: Individual streaming message with .content
                elif hasattr(result, "content") and result.content:
                    parsed = extract_json_block(result.content)
                    if not parsed:
                        continue
                    if "findings" in parsed:
                        for f in parsed["findings"]:
                            dim       = f.get("dimension", "").strip()
                            direction = f.get("direction", "").strip()
                            reasoning = f.get("reasoning", "").strip()
                            key = (dim, direction)
                            if dim and dim in breakdown and key not in seen_finding_keys:
                                seen_finding_keys.add(key)
                                reviewer_findings.append((dim, direction, reasoning))

        except Exception as e:
            from error_handler import log_error, is_rate_limit_error
            log_error("autogen_debate", "CompatibilityDebateEngine", e)
            if is_rate_limit_error(e):
                raise
            # Fall through with whatever findings were collected before the error

        # ── Deterministic rescoring (Python, not LLM) ─────────────────────────
        # Pass the already-normalised flat breakdown so sum() never touches dicts.
        if reviewer_findings:
            rescored       = apply_deterministic_rescore(breakdown, reviewer_findings)
            reviewed_score = rescored["score"]
            reviewed_dims  = rescored["reviewed_dimensions"]
        else:
            reviewed_score = base_score
            reviewed_dims  = []

        delta = round(reviewed_score - base_score, 3)

        # ── Build human-readable adjustment_reason ────────────────────────────
        if reviewer_findings:
            parts = []
            for dim, direction, reasoning in reviewer_findings:
                dim_label = dim.replace("target_", "").replace("_", " ").title()
                dir_word  = "upward" if direction == "increase" else "downward"
                parts.append(f"{dim_label} adjusted {dir_word}: {reasoning}")

            if abs(delta) > 0.02:
                all_decreased = all(d == "decrease" for _, d, _ in reviewer_findings)
                all_increased = all(d == "increase" for _, d, _ in reviewer_findings)
                if all_decreased:
                    parts.append("Overall partnership fit weaker than initial assessment.")
                elif all_increased:
                    parts.append("Overall partnership fit stronger than initial assessment.")
                else:
                    parts.append("Mixed adjustments applied; overall compatibility revised.")

            adjustment_reason = " ".join(parts)

        else:
            adjustment_reason = (
                "Governance review completed. The compatibility assessment aligns with "
                "the commercial context — no adjustments were warranted."
            )

        # ── Classification ────────────────────────────────────────────────────
        classification = "proceed" if reviewed_score >= 0.6 else "do_not_proceed"

        print(f"\n{'='*50}")
        print(f"✓ Governance Review Complete")
        print(f"  Base Score:     {base_score}")
        print(f"  Reviewed Score: {reviewed_score}  (delta: {delta:+.3f})")
        print(f"  Assessment:     {classification}")
        print(f"  Dims Reviewed:  {', '.join(sorted(reviewed_dims)) if reviewed_dims else 'None'}")
        print(f"\n  Reasoning:\n  {adjustment_reason}")
        print(f"{'='*50}\n")

        return AgentResponse(
            base_score=base_score,
            reviewed_score=reviewed_score,
            classification=classification,
            adjustment_reason=adjustment_reason,
            reviewed_dimensions=sorted(reviewed_dims),
        ).model_dump()