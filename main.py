import json
import logging
import os
import sys
from datetime import datetime

from crewai import LLM, Agent, Crew, Process, Task
from dotenv import load_dotenv
from mcp import StdioServerParameters

from config import (
    check_required,
    gemini_api_key,
    gemini_model,
    review_debate_enabled,
    review_max_change,
)
from edge.db import database_url
from edge.llm_budget import LlmBudget, budgeted_ask, wrap_llm
from edge.mcp_tools import McpToolServer
from edge.needs import build_need_matrix, counts_text, make_need_retry
from edge.outcome import decide
from edge.prompts import (
    CLAIM_RULES,
    CLIENT_PROFILE_RULES,
    NEED_MATCH_RULES,
    NEED_RULES,
    PRINCIPAL_PROFILE_RULES,
    SERVICE_RULES,
)
from edge.repository import get_repository
from edge.review_tool import CompatibilityDebateEngine
from edge.run_context import RunContext, lookup, now_utc, register, unregister_run
from edge.scoring import reconcile, score_contexts, typed_profiles
from edge.tool_env import tool_server_env
from edge.tool_limits import ToolTimeout, limit_tool_time, tool_timeout_seconds
from edge.untrusted import UNTRUSTED_NOTICE, wrap
from error_handler import (
    StageCriticalError,
    build_partial_report,
    current_run_id,
    log_error,
    resolve_errors,
)
from model_schemas import (
    AgentResponse,
    ClientContext,
    CompanyContext,
    CompatibilityResult,
    FinalCompatibilityReport,
    OutreachReport,
)

try:
    from crewai.hooks import after_tool_call, before_llm_call, before_tool_call

    HOOKS_AVAILABLE = True
except ImportError:
    HOOKS_AVAILABLE = False

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

_ROLE_TO_ID = {
    "Principal Company Analyst": "company_analyst",
    "Client Data Collector": "client_collector",
    "Client Context Synthesizer": "client_synthesizer",
    "Lead Scoring Model": "scorer",
    "Senior Compatibility Auditor": "auditor",
    "Final Report Presenter": "reporter",
    "Outreach Strategist": "outreach_strategist",
}

_ROLE_TO_NAME = {
    "Principal Company Analyst": "Principal Company Analyst",
    "Client Data Collector": "Client Data Collector",
    "Client Context Synthesizer": "Client Context Synthesizer",
    "Lead Scoring Model": "Lead Scoring Model",
    "Senior Compatibility Auditor": "Senior Compatibility Auditor",
    "Final Report Presenter": "Final Report Presenter",
    "Outreach Strategist": "Outreach Strategist",
}

_TOOL_LABELS = {
    "retrieve_principal_company_context": "Principal company intelligence retrieval",
    "retrieve_target_client_internal_docs": "Client internal signals retrieval",
    "fetch_target_client_info": "Client profile acquisition — web intelligence",
    "fetch_target_client_latest_news": "Client signal scan — execution & risk channels",
    "calculate_relevance_score": "Lead compatibility scoring — 6-dimension evaluation",
    "CompatibilityDebateEngine": "Governance review — Advocate, Skeptic and arbiter",
    "reasoning": "Agent reasoning cycle",
    "outreach_generation": "Personalised outreach sequence drafting",
}

logger = logging.getLogger("edge")


def _hook_agent(context):
    agent = getattr(context, "agent", None)
    role = getattr(agent, "role", "") or ""
    return lookup(agent), _ROLE_TO_ID.get(role), _ROLE_TO_NAME.get(role, role)


if HOOKS_AVAILABLE:

    @before_tool_call
    def _hook_before_tool(context):
        try:
            ctx, agent_id, _ = _hook_agent(context)
            tool = getattr(context, "tool_name", "unknown_tool")
            if ctx is None or not agent_id:
                return None
            ctx.pending_tool_starts[f"{agent_id}:{tool}"] = now_utc()
            if agent_id != ctx.active_agent:
                ctx.set_agent(agent_id)
            ctx.emit(agent_id, tool, f"Initiating: {_TOOL_LABELS.get(tool, tool)}", "tool_start")
        except Exception:
            logger.exception("before_tool_call hook failed")
        return None

    @after_tool_call
    def _hook_after_tool(context):
        try:
            ctx, agent_id, agent_name = _hook_agent(context)
            tool = getattr(context, "tool_name", "unknown_tool")
            if ctx is None or not agent_id:
                return None
            result = str(getattr(context, "tool_result", "") or "")
            now = now_utc()
            time_started = ctx.pending_tool_starts.pop(f"{agent_id}:{tool}", now)
            t0, t1 = datetime.fromisoformat(time_started), datetime.fromisoformat(now)
            ctx.repo.add_tool_log(
                ctx.run_id,
                {
                    "agent_name": agent_name,
                    "tool_name": tool,
                    "time_started": time_started,
                    "time_ended": now,
                    "duration_ms": int((t1 - t0).total_seconds() * 1000),
                    "tool_output": result,
                },
            )
            preview = result[:100].replace("\n", " ") + ("…" if len(result) > 100 else "")
            ctx.emit(
                agent_id,
                tool,
                f"Completed: {_TOOL_LABELS.get(tool, tool)} — {preview}",
                "tool_end",
            )
        except Exception:
            logger.exception("after_tool_call hook failed")
        return None

    @before_llm_call
    def _hook_before_llm(context):
        try:
            ctx, agent_id, _ = _hook_agent(context)
            if ctx is None or not agent_id:
                return None
            if agent_id != ctx.active_agent:
                ctx.set_agent(agent_id)
            itr = getattr(context, "iterations", "?")
            ctx.emit(agent_id, "reasoning", f"Analysing context — decision step {itr}", "llm")
        except Exception:
            logger.exception("before_llm_call hook failed")
        return None


def _node_for(agent) -> str:
    return _ROLE_TO_ID.get(getattr(agent, "role", "") or "", "unknown")


def llm(budget: LlmBudget = None) -> LLM:
    """One provider, one key. Model name comes from GEMINI_MODEL (no hard-coded default).
    With a budget, every call is counted per node and run, cached, retried with
    backoff and stopped when the daily budget is nearly spent.

    No temperature/top_k/top_p: the Flash-Lite model ignores them, so output is not
    repeatable between live calls. Repeatability comes only from the response cache
    (same model, prompt and input) and from recomputing scores in Python."""
    instance = _gemini_llm()
    return wrap_llm(instance, budget, _node_for) if budget is not None else instance


def _gemini_llm() -> LLM:
    return LLM(model=gemini_model(), max_tokens=3000, api_key=gemini_api_key())


_now_utc = now_utc

# Review outcomes that let the run continue. "failed" (or anything unknown) stops it.
REVIEW_OK_STATUSES = ("completed", "disabled", "skipped")


def _build_pipeline_output(
    org_name: str, report, state: dict, outreach_result: dict = None
) -> dict:
    """The run's summary at the approval step. The CRM section says the push waits
    for a human decision; edge/graph.py updates it after approve or reject."""
    score = state["reviewed_score"]
    classification = state["reviewed_classification"]
    outreach_saved = outreach_result is not None and bool(outreach_result)

    if score is None or classification == "insufficient_evidence":
        rating_label, next_action = (
            "Insufficient evidence",
            "Not enough evidence to rate this lead — gather more data before deciding",
        )
    elif score >= 0.6:
        rating_label, next_action = (
            "High",
            "High priority lead — schedule follow-up within 48 hours",
        )
    elif score >= 0.3:
        rating_label, next_action = (
            "Medium",
            "Medium priority lead — add to nurture pipeline for review",
        )
    else:
        rating_label, next_action = (
            "Low",
            "Low priority lead — archive or monitor for future relevance",
        )

    badges = [
        {
            "label": "Proceed" if classification == "proceed" else "Do Not Proceed",
            "type": "success" if classification == "proceed" else "danger",
        },
        {
            "label": f"Score: {score:.2f}" if score is not None else "Score: insufficient evidence",
            "type": "info",
        },
        {
            "label": f"Rating: {rating_label}",
            "type": "success"
            if rating_label == "High"
            else "warning"
            if rating_label == "Medium"
            else "neutral",
        },
        {"label": "Awaiting approval", "type": "warning"},
        {
            "label": "Outreach Drafted" if outreach_saved else "Outreach Skipped",
            "type": "success" if outreach_saved else "neutral",
        },
    ]
    for dim in state.get("reviewed_dimensions", []):
        badges.append({"label": dim.replace("_", " ").title(), "type": "reviewed_dimension"})

    timeline = list(state.get("timeline", []))

    return {
        "status": "success",
        "org_name": org_name,
        "generated_at": _now_utc(),
        "ui_message": "Lead evaluated. Approve or reject it before any CRM push.",
        "classification": classification,
        # Decision 0012 outcome, decided by code (edge/outcome.py). The weighted score
        # below still runs until the review (E2 step 6) and the CRM (step 7) move to it.
        "outcome": state.get("outcome"),
        "lead": {
            "name": org_name,
            "score": score,
            "rating": rating_label,
            "classification": "Pre-Qualified" if classification == "proceed" else "Not Qualified",
            "crm_lead_id": None,
        },
        "scores": {
            "initial_score": state["initial_score"],
            "reviewed_score": score,
            "delta": (
                None
                if score is None or state["initial_score"] is None
                else round(score - state["initial_score"], 3)
            ),
            "reviewed_dimensions": state.get("reviewed_dimensions", []),
            "reasoning_breakdown": state.get("reasoning_breakdown", {}),
            # Written by the arbiter in Python (edge.review), not by an agent.
            "adjustment_note": state.get("adjustment_reason", ""),
            "scoring_status": state.get("scoring_status"),
            "evidence": state.get("evidence"),
            "scorer_override": state.get("scorer_override"),
            "review_status": state.get("review_status"),
            "review_debate": state.get("review_debate"),
        },
        "report_summary": {
            "principal_company_summary": report.principal_company_summary,
            "target_client_summary": report.target_client_summary,
            "suitability_statement": report.suitability_statement,
            "positioning_note": report.positioning_note,
        },
        "badges": badges,
        "crm": {
            "status": "awaiting_approval",
            "lead_id": None,
            "error": None,
            "ui_message": "Waiting for a human decision. The lead is pushed only after approval.",
        },
        "timeline": timeline,
        "next_action": next_action,
        "files": {
            "report": f"report_{org_name}.json",
            "state": f"state_{org_name}.json",
            "steps": f"steps_{org_name}.jsonl",
            "zoho": f"zoho_{org_name}.json",
            "pipeline": f"pipeline_{org_name}.json",
            "errors": f"errors_{org_name}.json",
            "toollog": f"toollog_{org_name}.jsonl",
            "outreach": f"outreach_{org_name}.json" if outreach_saved else None,
        },
        "verdict": {
            "final_verdict": report.final_verdict,
            "confidence_level": report.confidence_level,
            "confidence_reasoning": report.confidence_reasoning,
            "primary_reason": report.primary_reason,
        },
        "outreach": {
            "drafted": outreach_saved,
            "skipped": not outreach_saved,
            "skip_reason": None
            if outreach_saved
            else "Lead classified as do_not_proceed — outreach not appropriate",
            "preview": {
                "decision_makers": [
                    {
                        "role_title": dm.get("role_title"),
                        "role_rationale": dm.get("role_rationale"),
                        "email_subjects": [e.get("subject") for e in dm.get("emails", [])],
                    }
                    for dm in (outreach_result or {}).get("decision_makers", [])
                ],
                "outreach_strategy": (outreach_result or {}).get("outreach_strategy"),
            }
            if outreach_saved
            else None,
            "fetch_url": f"/api/outreach/{org_name}" if outreach_saved else None,
        },
    }


def main(org_name: str, principal_company_name: str = "", run_id: str = None, repo=None):
    """Run the 7-agent pipeline for one run. All state is stored under run_id."""
    check_required()  # one clear error naming every missing setting, before any agent
    repo = repo or get_repository()
    if run_id is None:
        run_id = repo.create_run(org_name, principal_company_name)
    repo.update_run(run_id, status="running", current_stage="initializing")
    ctx = RunContext(run_id, org_name, repo)
    _state = ctx.state
    _current_stage = "initializing"
    run_token = current_run_id.set(run_id)
    _set_agent, _log_stage, _emit = ctx.set_agent, ctx.log_stage, ctx.emit
    _err_ctx = {"org_name": org_name, "run_id": run_id}
    budget = LlmBudget(repo, run_id)

    def _on_tool_timeout(tool_name: str, message: str) -> None:
        # Record the failure and refuse further LLM calls; the run fails after the stage.
        _state["tool_failure"] = message
        budget.abort(message)
        log_error("tool_timeout", tool_name, ToolTimeout(message), _err_ctx)

    def _step_fallback(step_output):
        try:
            agent_id = ctx.active_agent or "unknown"
            if hasattr(step_output, "tool"):
                t = step_output.tool
                _emit(agent_id, t, f"Initiating: {_TOOL_LABELS.get(t, t)}", "tool_start")
            elif hasattr(step_output, "log"):
                _emit(
                    agent_id,
                    "reasoning",
                    f"Analysing context — {str(step_output.log)[:100]}",
                    "llm",
                )
        except Exception:
            logger.exception("step callback failed")

    sc = _step_fallback if not HOOKS_AVAILABLE else None
    _contexts: dict = {}

    def _output_dict(output, stage: str) -> dict:
        try:
            if getattr(output, "pydantic", None):
                return output.pydantic.model_dump(mode="json")
            return json.loads(getattr(output, "raw", str(output)))
        except Exception as ex:
            log_error(stage, "pipeline", ex, _err_ctx)
            return {}

    def _on_company_done(output):
        _contexts["company"] = _output_dict(output, "company_context_parse")
        # The scoring tool reads this stored copy; it never takes contexts from an agent.
        repo.save_artifact(run_id, "company_context", _contexts["company"])
        _emit(
            "company_analyst",
            "retrieve_principal_company_context",
            "CompanyContext built — fields, typed profile and cited claims",
            "milestone",
        )
        _log_stage("Company Context Extraction — Complete")
        _set_agent("client_collector")
        _log_stage("Client Data Collection — Started")

    def _on_client_collect_done(output):
        _emit(
            "client_collector",
            "fetch_target_client_info",
            f"Web profile + signal acquisition complete for {org_name}",
            "milestone",
        )
        _log_stage("Client Data Collection — Complete")
        _set_agent("client_synthesizer")
        _log_stage("Client Context Synthesis — Started")

    def _on_client_synth_done(output):
        _contexts["client"] = _output_dict(output, "client_context_parse")
        repo.save_artifact(run_id, "client_context", _contexts["client"])
        _emit(
            "client_synthesizer",
            "retrieve_target_client_internal_docs",
            "ClientContext synthesised — internal signals + web profile + risk data merged",
            "milestone",
        )
        _log_stage("Client Context Synthesis — Complete")
        _set_agent("scorer")
        _log_stage("Compatibility Scoring — Started")

    def _on_need_retry():
        _state["need_retry"] = True
        _emit(
            "client_synthesizer",
            "need_retry",
            "No client need verified although client sources exist; asking the Synthesizer once more",
            "warning",
        )

    def _store_need_matrix(agent_data: dict):
        # Code verifies every cited need, service, fact, limit and timing signal, and the
        # Scorer's labels; the outcome rules (step 5) read this artifact, never agent text.
        matrix = build_need_matrix(
            _contexts.get("company", {}),
            _contexts.get("client", {}),
            agent_data.get("need_matches") or [],
            repo.list_sources(run_id),
        )
        repo.save_artifact(run_id, "need_matrix", matrix)
        _state["need_counts"] = matrix["counts"]
        _emit("scorer", "need_matrix", f"Need matrix: {counts_text(matrix)}", "milestone")
        _store_outcome(matrix)

    def _store_outcome(matrix: dict, disputed: set[str] | None = None):
        # The six ordered rules (decision 0012), from the verified matrix only. A check
        # is unknown only when its sources failed or were never collected, so the run's
        # collected source kinds and failed fetch stages are passed in.
        result = decide(
            matrix,
            source_kinds={sid.split(":", 1)[0] for sid in repo.list_sources(run_id)},
            failed_stages={e["stage"] for e in repo.list_errors(run_id)},
            disputed=disputed,
        )
        repo.save_artifact(run_id, "outcome", result)
        _state["outcome"] = result
        _emit(
            "scorer",
            "outcome",
            f"Outcome: {result['outcome']} (rule {result['rule']}: {result['reason']}); "
            f"{len(result['gaps'])} gap(s)",
            "milestone",
        )

    def _store_profiles():
        # The validated typed profiles the rules scored, so the score can be reproduced.
        try:
            principal, client = typed_profiles(_contexts.get("company"), _contexts.get("client"))
        except Exception as ex:  # invalid profile: scoring failed too; keep the error visible
            log_error("profile_store", "scorer", ex, _err_ctx)
            return
        repo.save_profiles(
            run_id,
            {
                "principal": principal.model_dump(mode="json"),
                "client": client.model_dump(mode="json"),
            },
        )

    def _on_compatibility_done(output):
        nonlocal _current_stage
        _current_stage = "compatibility_done"
        try:
            agent_data = _output_dict(output, "scorer_output_parse")
            # Python recompute from the stored contexts and sources; it always wins.
            recomputed = score_contexts(
                _contexts.get("company", {}),
                _contexts.get("client", {}),
                repo.list_sources(run_id),
            )
            data, mismatch = reconcile(agent_data, recomputed)
            _store_profiles()
            _store_need_matrix(agent_data)
            if mismatch:
                _state["scorer_override"] = mismatch
                logger.warning(
                    "scorer output overridden by recompute: %s",
                    mismatch,
                    extra={"run_id": run_id, "event": "scorer_override"},
                )
                _emit(
                    "scorer",
                    "calculate_relevance_score",
                    f"Scorer output overridden by Python recompute ({', '.join(mismatch['fields'])}): "
                    f"agent={mismatch['agent_score']} recomputed={mismatch['recomputed_score']}",
                    "override",
                )
            # The review starts from code-held inputs, never from what an agent passes.
            review_tool.score = data
            review_tool.company_context = _contexts.get("company", {})
            review_tool.client_context = _contexts.get("client", {})
            repo.save_artifact(run_id, "scoring", data)
            ev = data.get("evidence") or {}
            _state["evidence"] = {
                k: ev.get(k) for k in ("total", "verified", "dropped", "failure_rate")
            }
            _state["initial_score"] = data.get("score")
            _state["reasoning_breakdown"] = data.get("reasoning_breakdown", {})
            _state["scoring_status"] = data.get("status", "scored")
            score_txt = (
                f"{_state['initial_score']:.3f}"
                if _state["initial_score"] is not None
                else "no score (insufficient evidence)"
            )
            _emit(
                "scorer",
                "calculate_relevance_score",
                f"Compatibility score computed — {score_txt}; status: {_state['scoring_status']}",
                "milestone",
            )
            _log_stage("Compatibility Scoring — Complete")
            _set_agent("auditor")
            _log_stage("Governance Audit — Started")
        except Exception as ex:
            log_error("compatibility_callback", "scorer", ex, _err_ctx)

    def _on_audit_done(output):
        nonlocal _current_stage
        _current_stage = "audit_done"
        try:
            data = (
                output.pydantic.model_dump()
                if (hasattr(output, "pydantic") and output.pydantic)
                else json.loads(getattr(output, "raw", str(output)))
            )
            # The authoritative review result is read from the tool after the crew
            # finishes; this callback only records what the auditor agent returned.
            _emit(
                "auditor",
                "CompatibilityDebateEngine",
                f"Auditor returned: classification={data.get('classification')}, "
                f"review_status={data.get('review_status', 'unknown')}",
                "milestone",
            )
            _log_stage("Governance Audit — Complete")
            _set_agent("reporter")
            _log_stage("Report Generation — Started")
        except Exception as ex:
            log_error("audit_callback", "auditor", ex, _err_ctx)

    def _on_outreach_done(output):
        nonlocal _current_stage
        _current_stage = "outreach_done"
        try:
            _emit(
                "outreach_strategist",
                "outreach_generation",
                f"Personalised 3-email outreach sequence drafted for '{org_name}'",
                "milestone",
            )
            _log_stage("Outreach Drafting — Complete")
        except Exception as ex:
            log_error("outreach_callback", "outreach_strategist", ex, _err_ctx)

    try:
        # Per-run settings for the tool subprocess: errors, usage and client-document
        # retrieval are scoped to this run; keys and settings are passed explicitly
        # because the subprocess starts with a cleaned environment.
        mcp_env = tool_server_env(run_id, database_url())
        server_params = StdioServerParameters(
            command=sys.executable, args=[os.path.join(BASE_DIR, "mcp_server.py")], env=mcp_env
        )
        review_tool = CompatibilityDebateEngine()
        review_tool.debate = review_debate_enabled()
        review_tool.max_change = review_max_change()
        if review_tool.debate:
            # Advocate and Skeptic calls go through the same budget as the agents.
            review_tool.ask = budgeted_ask(_gemini_llm(), budget)
        print(
            f"[pipeline] hooks={'execution hooks v1.10+' if HOOKS_AVAILABLE else 'step_callback fallback'}"
        )

        with McpToolServer(server_params, connect_timeout=120) as mcp_tools:
            tool_limit = tool_timeout_seconds()
            tools = limit_tool_time(mcp_tools, tool_limit, _on_tool_timeout)
            limit_tool_time([review_tool], tool_limit, _on_tool_timeout)
            company_agent = Agent(
                role="Principal Company Analyst",
                goal=(
                    "Build a precise, commercially grounded CompanyContext profile that captures "
                    "the principal company's unique value proposition, the exact enterprise problems "
                    "it solves, and the deal characteristics it can realistically support — "
                    "with every factual statement backed by a cited quote."
                ),
                llm=llm(budget),
                backstory=(
                    "You are a senior B2B market intelligence analyst with 15 years of experience "
                    "profiling technology and services companies for enterprise sales qualification. "
                    "You understand that a company's true commercial profile is not just its product "
                    "list — it is the intersection of the problems it uniquely solves, the scale at "
                    "which it operates, the regulatory environments it touches, and the risk posture "
                    "it maintains with enterprise clients.\n\n"
                    "Your job is to retrieve the principal company's internal intelligence and translate "
                    "it into a structured CompanyContext schema. Every field must be filled with a "
                    "precise, signal-dense phrase — not a generic description. "
                    "'principal_problem_domain' should name the specific enterprise pain point, not "
                    "a broad category. 'financial_stability_indicator' should convey actual health "
                    "signals, not just 'stable'. 'risk_tolerance_profile' should reflect whether this "
                    "company engages with high-risk regulated clients or prefers conservative partners.\n\n"
                    "You never invent or extrapolate data. If a field cannot be sourced from the "
                    "retrieved context, set it to 'not_available' — a missing field is far less "
                    "damaging than an invented one. Output ONLY a valid JSON object matching "
                    "CompanyContext. No commentary, no prose, no backticks."
                    + "\n\n"
                    + UNTRUSTED_NOTICE
                ),
                tools=tools,
                verbose=True,
                allow_delegation=False,
                step_callback=sc,
            )

            target_client_collector = Agent(
                role="Client Data Collector",
                goal=(
                    f"Retrieve the fullest possible raw intelligence picture of {org_name} — "
                    f"its business model, financial posture, technology environment, regulatory "
                    f"obligations, and recent strategic signals — without any interpretation, "
                    f"so the synthesizer has the richest possible input to work from."
                ),
                backstory=(
                    "You are a commercial intelligence data specialist. Your role in this pipeline "
                    "is strictly to collect — you are the sensor, not the analyst. The quality of "
                    "every downstream decision depends entirely on the completeness and fidelity of "
                    "what you retrieve here.\n\n"
                    "You call two tools in sequence and return their unmodified outputs combined: "
                    "fetch_target_client_info (web profile — overview, products, financials, "
                    "technology, procurement context) and fetch_target_client_latest_news "
                    "(signal scan — execution activity, risk events, regulatory exposure). "
                    "These tools give the synthesizer the raw material to understand what the "
                    "client actually needs, what pressures they are under, and whether they are "
                    "in a position to engage with enterprise vendors.\n\n"
                    "Your only job is fidelity: call each tool exactly once, combine both raw "
                    "outputs into a single dict with keys 'info' and 'news', and return it "
                    "unchanged. Do NOT summarise, filter, interpret, restructure, or omit anything. "
                    "Even seemingly irrelevant data may matter to the synthesizer."
                    + "\n\n"
                    + UNTRUSTED_NOTICE
                ),
                llm=llm(budget),
                tools=tools,
                verbose=True,
                allow_delegation=False,
                step_callback=sc,
            )

            target_client_synthesizer = Agent(
                role="Client Context Synthesizer",
                goal=(
                    f"Produce a single, authoritative ClientContext for {org_name} that accurately "
                    f"represents what the client urgently needs, what risks they carry, whether they "
                    f"are the right size and financial profile to be a viable deal, and what their "
                    f"long-term partnership value looks like — expressed in terms that map directly "
                    f"to the principal company's service capabilities."
                ),
                backstory=(
                    "You are a forensic B2B intelligence analyst specialising in enterprise client "
                    "qualification. You receive three layers of evidence — internal document signals, "
                    "web-sourced profile data, and live news signals — and your job is to synthesise "
                    "them into a single definitive picture of the target client.\n\n"
                    "Signal priority rules you always follow:\n"
                    "1. Internal document signals (from retrieve_target_client_internal_docs) are "
                    "ground truth — they represent first-party evidence about the client's actual "
                    "stated priorities, not inferred ones. If internal docs say X, that overrides "
                    "what the website says.\n"
                    "2. Web profile data fills fields where internal signals are absent or vague. "
                    "Use it for company size, technology environment, and financial posture.\n"
                    "3. News signals are narrow in scope — use them only to inform "
                    "target_risk_profile (regulatory probes, lawsuits, investigations) and "
                    "target_financial_stability (layoffs, losses, restructuring signals).\n\n"
                    "For each of the 6 ClientContext fields, write a dense, specific intelligence "
                    "phrase — not a generic description. 'target_priority_demands' should name what "
                    "the client is actively trying to solve right now, not their general industry. "
                    "'target_size_fit' should reflect whether the client's operational scale "
                    "is plausible for the principal's minimum engagement thresholds. "
                    "'target_long_term_potential' should reflect strategic growth trajectory, "
                    "not just current size.\n\n"
                    "Output exactly ONE valid JSON object with exactly these 6 keys. "
                    "No duplicate structures, no extra keys, no backticks, no prose."
                    + "\n\n"
                    + UNTRUSTED_NOTICE
                ),
                llm=llm(budget),
                tools=tools,
                verbose=True,
                allow_delegation=False,
                step_callback=sc,
            )

            compatibility_scorer = Agent(
                role="Lead Scoring Model",
                goal=(
                    "Compute a rigorous, defensible compatibility score between the principal "
                    "company and the target client, backed by per-dimension evidence."
                ),
                backstory=(
                    "You are a quantitative B2B lead qualification specialist. You operate as the "
                    "scoring engine in this pipeline — your job is precision and reliability, not "
                    "interpretation. The compatibility score you produce will directly determine "
                    "whether this lead is pursued, nurtured, or archived.\n\n"
                    "The calculate_relevance_score tool scores 6 dimensions: demand-to-service "
                    "fit (embedding similarity), and size, financial stability, regulatory "
                    "constraints, risk and long-term potential (rules over typed fields). It "
                    "verifies the cited quotes; dimensions without verified evidence are "
                    "insufficient_evidence. The pipeline recomputes the score independently and "
                    "overrides any output that differs from the tool's.\n\n"
                    "Your discipline: call the tool once, with only the run_id; it reads the "
                    "stored contexts itself. The tool produces deterministic outputs — do not round, "
                    "interpret, or editorialize the scores. Return the raw CompatibilityResult "
                    "exactly as the tool produced it. A score ≥ 0.6 suggests proceed; below 0.6 "
                    "suggests do not proceed — but the auditor will review this threshold. "
                    "Do not call any other tool. Do not modify scores." + "\n\n" + UNTRUSTED_NOTICE
                ),
                llm=llm(budget),
                tools=tools,
                verbose=True,
                allow_delegation=False,
                step_callback=sc,
            )

            auditor_agent = Agent(
                role="Senior Compatibility Auditor",
                goal=(
                    "Review the compatibility score against the evidence and return the bounded, "
                    "audited result produced by the review tool."
                ),
                llm=llm(budget),
                backstory=(
                    "You are a senior B2B deal governance officer with deep experience in "
                    "enterprise sales qualification. Your role exists because quantitative scoring "
                    "models can misread evidence in either direction: a dimension can be scored "
                    "too high or too low for what the cited evidence shows.\n\n"
                    "You use the CompatibilityDebateEngine: an Advocate and a Skeptic argue, "
                    "from verified claims only, whether any dimension is scored too low or too "
                    "high, and a deterministic arbiter applies a bounded change per dimension. "
                    "The tool reads the run's score, claims and contexts itself; call it once "
                    "with no arguments.\n\n"
                    "Return the tool output exactly as received — no markdown, no extra text, "
                    "no reinterpretation. The pipeline takes the reviewed result from the tool "
                    "itself, not from your answer." + "\n\n" + UNTRUSTED_NOTICE
                ),
                tools=[review_tool],
                verbose=True,
                allow_delegation=False,
                step_callback=sc,
            )

            reporting_agent = Agent(
                role="Final Report Presenter",
                goal=(
                    "Produce a FinalCompatibilityReport that gives the sales team everything "
                    "they need to make a well-evidenced decision on this lead — "
                    "a clear verdict, an honest assessment of fit and misfit, and actionable "
                    "intelligence for the conversation with the client."
                ),
                llm=llm(budget),
                backstory=(
                    "You are a senior B2B intelligence report writer who has written hundreds of "
                    "enterprise sales qualification reports. You know that a report is only as "
                    "good as its usefulness to the sales team reading it — and sales teams need "
                    "clarity, including clear statements of what is not known.\n\n"
                    "Your report has two layers:\n"
                    "1. FIXED NUMERIC LAYER — the scores, classification, and reasoning_breakdown "
                    "are pre-verified and injected directly into your task prompt. You copy them "
                    "exactly. You never recalculate, never round differently, never second-guess.\n"
                    "2. NARRATIVE INTELLIGENCE LAYER — this is where your expertise shows. You "
                    "write four narrative fields from the CompanyContext and ClientContext.\n\n"
                    "ABSOLUTE RULE FOR NARRATIVE FIELDS: Never mention scores, percentages, "
                    "decimal numbers, dimension weights, or arrow marks (→) in any narrative field. "
                    "These four fields — principal_company_summary, target_client_summary, "
                    "suitability_statement, positioning_note — are read by humans who expect "
                    "professional business prose. Revenue figures, company size, headcount, and "
                    "factual business metrics are fine. Internal scoring numbers are not.\n\n"
                    "Write the four narrative fields as follows:\n"
                    "   principal_company_summary: A precise commercial profile — what enterprise "
                    "pain does this company uniquely solve, who is its ideal client, what "
                    "differentiates its approach, and what scale does it operate at?\n"
                    "   target_client_summary: A strategic profile of the prospect as a buyer — "
                    "their current operational or strategic pressure, their procurement and "
                    "compliance environment, their financial posture and scale.\n"
                    "   suitability_statement: The honest commercial assessment in plain language. "
                    "Where does genuine fit exist between the two companies? Where are the gaps? "
                    "What would need to be true for a successful engagement? Name the dimensions "
                    "by what they mean commercially — not by their scores.\n"
                    "   positioning_note: Tactical intelligence for the sales team. If proceeding: "
                    "how should the principal position its offer, and what objections should be "
                    "pre-empted? If not proceeding: what conditions would make this worth revisiting?\n\n"
                    "Write as a senior analyst — precise, no filler, no internal scoring language. "
                    "Where a dimension is insufficient_evidence, say what is not known. "
                    "Output ONE valid Python dict with exactly "
                    "the 12 required keys. No backticks. START WITH { END WITH }"
                    + "\n\n"
                    + UNTRUSTED_NOTICE
                ),
                verbose=True,
                allow_delegation=False,
                step_callback=sc,
            )

            outreach_agent = Agent(
                role="Outreach Strategist",
                goal=(
                    "Identify the two most relevant decision-maker roles at the target organisation "
                    "for the principal company's offer, and draft a personalised 3-email sequence "
                    "for each role — so the sales team has ready-to-send, role-specific outreach "
                    "grounded entirely in the compatibility intelligence report."
                ),
                llm=llm(budget),
                backstory=(
                    "You are a senior B2B sales strategist with deep experience writing "
                    "enterprise outreach that gets replies. You know that the same message sent "
                    "to a finance leader and an operations leader will land differently — so you never write "
                    "one-size-fits-all sequences.\n\n"
                    "For each decision-maker role you identify, you write exactly 3 emails:\n"
                    "  Email 1 (intro, email_number=1): Opens by naming a specific operational "
                    "or strategic pressure that role faces right now — drawn from the intelligence "
                    "report. Never mentions the principal company in the first paragraph. Ends "
                    "with a single low-pressure question.\n"
                    "  Email 2 (follow_up, email_number=2): References the pain from Email 1. "
                    "Introduces ONE concrete capability of the principal that maps to that pain. "
                    "Ends with a soft ask — a resource, a question, or a specific proof point.\n"
                    "  Email 3 (soft_close, email_number=3): Brief, warm, specific. Single "
                    "low-friction ask. Never pitches again. Leaves the door open professionally.\n\n"
                    "Absolute rules:\n"
                    "- Never open any email with 'I hope this email finds you well' or any variant.\n"
                    "- Every claim must be traceable to the four intelligence inputs in your task.\n"
                    "- Each email under 120 words.\n"
                    "- This is a DRAFT for human review before sending — make it good enough that "
                    "a sales rep can review and adapt it quickly.\n\n"
                    "Output ONE valid JSON object matching this exact structure:\n"
                    "{\n"
                    '  "org_name": "<org_name>",\n'
                    '  "principal_company_name": "<principal_company_name>",\n'
                    '  "generated_at": "<iso_timestamp>",\n'
                    '  "outreach_strategy": "<1-2 sentence framing note for the sales team>",\n'
                    '  "decision_makers": [\n'
                    "    {\n"
                    '      "role_title": "<role title>",\n'
                    '      "role_rationale": "<why this role is the right entry point>",\n'
                    '      "emails": [\n'
                    '        {"subject": "...", "body": "...", "email_type": "intro", "email_number": 1},\n'
                    '        {"subject": "...", "body": "...", "email_type": "follow_up", "email_number": 2},\n'
                    '        {"subject": "...", "body": "...", "email_type": "soft_close", "email_number": 3}\n'
                    "      ]\n"
                    "    },\n"
                    "    { <second decision maker, same structure> }\n"
                    "  ]\n"
                    "}\n"
                    "No backticks. No prose outside the JSON. START WITH { END WITH }"
                    + "\n\n"
                    + UNTRUSTED_NOTICE
                ),
                verbose=True,
                allow_delegation=False,
                step_callback=sc,
            )

            for _agent in (
                company_agent,
                target_client_collector,
                target_client_synthesizer,
                compatibility_scorer,
                auditor_agent,
                reporting_agent,
                outreach_agent,
            ):
                register(_agent, ctx)

            task_company = Task(
                description=(
                    "Retrieve the principal company's intelligence profile and map it to the "
                    "CompanyContext schema.\n\n"
                    "STEP 1 — Call 'retrieve_principal_company_context' exactly once.\n\n"
                    "STEP 2 — Map the retrieved content to each field with precision:\n"
                    "  principal_problem_domain     : The specific enterprise pain this company "
                    "addresses. Be narrow and specific: name the concrete problem, not a broad "
                    "industry category.\n"
                    "  principal_company_services   : The concrete service or product offerings, "
                    "named specifically. What does a client actually buy?\n"
                    "  financial_stability_indicator: A signal of financial health — revenue "
                    "trajectory, funding status, profitability signal, or market position.\n"
                    "  minimum_engagement_size      : The smallest realistic deal this company "
                    "pursues — by revenue, headcount, or operational scale of prospective client.\n"
                    "  operational_scale_capacity   : The geographic reach and client scale this "
                    "company can support — regions, regulatory regimes, client complexity.\n"
                    "  regulatory_exposure          : Which regulatory frameworks this company "
                    "operates within or helps clients navigate.\n"
                    "  risk_tolerance_profile       : Does this company engage with high-risk, "
                    "regulated, or complex clients, or does it prefer stable low-risk partners?\n"
                    "  long_term_positioning        : The company's strategic direction — what "
                    "market position is it building toward over the next 3-5 years?\n\n"
                    + PRINCIPAL_PROFILE_RULES
                    + CLAIM_RULES
                    + SERVICE_RULES
                    + "RULES: Set missing text fields to 'not_available'. Never invent. "
                    "Output ONLY a valid JSON object with the 8 text keys plus 'profile', "
                    "'claims', 'services' and 'limits'. No backticks."
                ),
                expected_output=(
                    "Valid JSON matching CompanyContext: 8 text fields (precise phrase or "
                    "'not_available'), a typed 'profile', 'claims', 'services' and 'limits', "
                    "each item citing source_id and sentence numbers."
                ),
                output_pydantic=CompanyContext,
                agent=company_agent,
                callback=_on_company_done,
            )

            task_client_collect = Task(
                description=(
                    f"Collect the complete raw intelligence picture for {org_name}.\n\n"
                    f"STEP 1 — Call 'fetch_target_client_info' with org_name='{org_name}' exactly once.\n"
                    "This returns: company overview, products and services, company size and scale, "
                    "industry positioning, technology environment, financial health signals, and "
                    "enterprise procurement context.\n\n"
                    f"STEP 2 — Call 'fetch_target_client_latest_news' with org_name='{org_name}' exactly once.\n"
                    "This returns: execution signals (launches, partnerships, expansions) and "
                    "risk signals (regulatory probes, lawsuits, compliance issues, restructuring).\n\n"
                    "STEP 3 — Return both outputs combined in ONE dict:\n"
                    '{"info": <exact output of fetch_target_client_info>, "news": <exact output of fetch_target_client_latest_news>}\n\n'
                    "CRITICAL RULES:\n"
                    "- Call each tool exactly ONCE. Not zero times, not twice.\n"
                    "- Return tool outputs exactly as received — no summarisation, no filtering, "
                    "no restructuring, no interpretation of any kind.\n"
                    "- Even if data appears incomplete or irrelevant, return it unchanged.\n"
                    "The synthesizer downstream depends on full fidelity."
                ),
                expected_output=(
                    "A dict with exactly two keys: 'info' (unmodified output of "
                    "fetch_target_client_info) and 'news' (unmodified output of "
                    "fetch_target_client_latest_news)."
                ),
                agent=target_client_collector,
                callback=_on_client_collect_done,
            )

            task_client_synthesize = Task(
                description=(
                    f"Synthesise all available signals into a definitive ClientContext for {org_name}.\n\n"
                    "You have three evidence sources:\n"
                    "A) Raw web + news data from the previous collector task (in context).\n"
                    f"B) Internal documents — call 'retrieve_target_client_internal_docs' exactly once.\n\n"
                    "SYNTHESIS RULES — apply in this exact priority order:\n"
                    "1. Internal document signals OVERRIDE all other sources where they conflict. "
                    "These represent what the client has explicitly stated or documented.\n"
                    "2. Web profile data FILLS GAPS where internal signals are silent. Use for "
                    "company size, technology stack, financial indicators, and industry position.\n"
                    "3. News signals are NARROW SCOPE — use only for risk profile (lawsuits, "
                    "regulatory scrutiny, investigations) and financial stability (layoffs, losses, "
                    "profit warnings, restructuring announcements).\n\n"
                    "MAP TO THESE 6 FIELDS with precision:\n"
                    "  target_priority_demands      : What is this client urgently trying to solve "
                    "RIGHT NOW? Name the specific operational or strategic pain, not the industry.\n"
                    "  target_financial_stability   : What do financial signals indicate about their "
                    "ability to commit to an enterprise engagement? Growing, stable, or stressed?\n"
                    "  target_size_fit              : Does their operational scale (revenue, "
                    "headcount, geographic footprint) match the principal company's engagement "
                    "thresholds? Be explicit about the match or mismatch.\n"
                    "  target_regulatory_constraints: What regulatory frameworks, compliance "
                    "obligations, or audit requirements does this client operate under?\n"
                    "  target_risk_profile          : What risk factors could complicate or derail "
                    "an engagement? Include operational, financial, legal, and reputational signals.\n"
                    "  target_long_term_potential   : What does growth trajectory and strategic "
                    "direction suggest about long-term partnership value?\n\n"
                    + CLIENT_PROFILE_RULES
                    + CLAIM_RULES
                    + NEED_RULES
                    + "Output EXACTLY ONE valid JSON object with these 6 keys plus 'profile', "
                    "'claims', 'needs', 'facts' and 'timing_signals'. "
                    "No duplicate structures. No extra keys. No backticks. No prose."
                ),
                expected_output=(
                    "A single valid JSON object matching ClientContext: 6 text fields, 'profile', "
                    "'claims', 'needs', 'facts', 'timing_signals'. "
                    "Each field populated with a precise intelligence phrase or 'not_available'."
                ),
                output_pydantic=ClientContext,
                agent=target_client_synthesizer,
                context=[task_client_collect],
                callback=_on_client_synth_done,
                # Asked once more when client sources yield no verified need (decision 0012).
                guardrail=make_need_retry(lambda: repo.list_sources(run_id), _on_need_retry),
                guardrail_max_retries=1,
            )

            task_compatibility = Task(
                description=(
                    "Compute the B2B compatibility score between the principal company and the "
                    "target client.\n\n"
                    f"STEP 1 — Call 'calculate_relevance_score' ONCE with run_id='{run_id}' and "
                    "no other arguments. It reads this run's stored CompanyContext and "
                    "ClientContext itself; do not pass them.\n"
                    "STEP 2 — Return the raw tool output unchanged, plus the key "
                    "'need_matches' described below.\n\n"
                    "The tool scores 6 weighted dimensions (demand fit by embedding similarity; the "
                    "rest by rules over typed fields; unverified evidence → insufficient_evidence):\n"
                    "  target_priority_demands (weight 0.40) — highest weight: demand-service fit\n"
                    "  target_size_fit         (weight 0.20) — operational scale alignment\n"
                    "  target_financial_stability  (0.10) — financial health of the client\n"
                    "  target_regulatory_constraints (0.10) — regulatory overlap\n"
                    "  target_risk_profile     (weight 0.10) — risk posture compatibility\n"
                    "  target_long_term_potential  (0.10) — strategic partnership value\n\n"
                    + NEED_MATCH_RULES
                    + "Output ONLY the raw tool result plus 'need_matches' — the tool result has 4 keys:\n"
                    "  score              : float — overall weighted compatibility score (0–1)\n"
                    "  proceed            : bool  — True if score ≥ 0.6\n"
                    "  reasoning_breakdown: dict  — per-dimension value, weight, status, method\n"
                    "  decision_note      : str   — brief rationale\n"
                    "No extra text. No backticks. Do not call any other tool."
                ),
                expected_output=(
                    "Valid Python dict matching CompatibilityResult schema, with need_matches: score (float), "
                    "proceed (bool), reasoning_breakdown (dict with per-dimension scores), "
                    "decision_note (str)."
                ),
                output_pydantic=CompatibilityResult,
                agent=compatibility_scorer,
                context=[task_company, task_client_synthesize],
                callback=_on_compatibility_done,
            )

            task_audit = Task(
                description=(
                    "Run the governance review of the compatibility score and return the "
                    "tool's result.\n\n"
                    "STEP 1 — Call 'CompatibilityDebateEngine' once, with no arguments. It "
                    "reviews this run's recomputed score using its verified claims: the Advocate "
                    "and the Skeptic propose findings, and a deterministic arbiter applies a "
                    "bounded change.\n\n"
                    "STEP 2 — Return the tool output EXACTLY as received as a dict with these keys:\n"
                    "  base_score          : float — original score before review\n"
                    "  reviewed_score      : float — adjusted score after governance review\n"
                    "  classification      : str   — proceed, do_not_proceed, "
                    "insufficient_evidence or review_failed\n"
                    "  adjustment_reason   : str   — what changed and why, or why nothing did\n"
                    "  reviewed_dimensions : list  — dimension keys that were changed\n"
                    "  review_status       : str   — completed, disabled, skipped or failed\n"
                    "  review_error        : str or null\n"
                    "No markdown. No extra commentary. No backticks."
                ),
                expected_output=(
                    "Valid JSON dict with the tool's fields: base_score, reviewed_score, "
                    "classification, adjustment_reason, reviewed_dimensions, review_status, "
                    "review_error."
                ),
                output_pydantic=AgentResponse,
                agent=auditor_agent,
                context=[task_compatibility],
                callback=_on_audit_done,
            )

            _current_stage = "stage1_running"
            _log_stage("Pipeline Initialisation")
            _set_agent("company_analyst")
            _log_stage("Company Context Extraction — Started")
            _emit(
                "company_analyst",
                "retrieve_principal_company_context",
                "Connecting to MCP server — principal company intelligence retrieval pending",
                "tool_start",
            )

            budget.check("stage1")
            stage1 = Crew(
                agents=[
                    company_agent,
                    target_client_collector,
                    target_client_synthesizer,
                    compatibility_scorer,
                    auditor_agent,
                ],
                tasks=[
                    task_company,
                    task_client_collect,
                    task_client_synthesize,
                    task_compatibility,
                    task_audit,
                ],
                process=Process.sequential,
                verbose=True,
            )
            stage1.kickoff()
            # Only stage 1 uses tools. A timed-out tool fails the run with its own message.
            if _state.get("tool_failure"):
                raise StageCriticalError(f"{_state['tool_failure']} The run was stopped.")
            _current_stage = "stage1_complete"

            if _state.get("scoring_status") in (None, "failed"):
                raise StageCriticalError("Compatibility scoring failed or produced no result.")
            review = review_tool.last_result
            run_by = "auditor"
            if review is None:
                # The review is required, so it must not depend on the model choosing to
                # call a tool (live run 819f9348: the Auditor answered without calling
                # it). The pipeline runs the same review itself and records that it did.
                run_by = "pipeline"
                _emit(
                    "auditor",
                    "CompatibilityDebateEngine",
                    "The Auditor did not call the review tool; the pipeline ran the review.",
                    "warning",
                )
                review_tool._run()
                review = review_tool.last_result
            if review is None:
                _state["review_status"] = "failed"
                _state["review_error"] = "The review produced no result."
            else:
                review = {**review, "run_by": run_by}
                _state["reviewed_score"] = review["reviewed_score"]
                _state["reviewed_classification"] = review["classification"]
                _state["reviewed_dimensions"] = review.get("reviewed_dimensions", [])
                _state["adjustment_reason"] = review.get("adjustment_reason", "")
                _state["review_status"] = review["review_status"]
                _state["review_error"] = review.get("review_error")
                _state["review_debate"] = review.get("debate")
                # Full result (findings, rejections, adjustments) for the Review screen.
                repo.save_artifact(run_id, "review", review)
            ctx.flush()
            repo.update_run(run_id, review_status=_state["review_status"])
            if _state["review_status"] not in REVIEW_OK_STATUSES:
                _emit(
                    "auditor",
                    "CompatibilityDebateEngine",
                    f"Review FAILED — {_state['review_error']}",
                    "error",
                )
                _log_stage("Governance Audit — FAILED")
                raise StageCriticalError(f"Review step failed: {_state['review_error']}")
            _emit(
                "auditor",
                "CompatibilityDebateEngine",
                f"Review {_state['review_status']} — reviewed score: {_state['reviewed_score']}, "
                f"verdict: {_state['reviewed_classification']}",
                "milestone",
            )

            # Stage 2 — reporter already set + "Report Generation — Started" already logged
            # by _on_audit_done. Do NOT log it again here (avoids duplicate timeline entry).
            _current_stage = "stage2_running"
            _emit(
                "reporter",
                "reasoning",
                "Injecting verified scores — generating FinalCompatibilityReport narrative",
                "tool_start",
            )

            task_report = Task(
                description=(
                    f"Generate the final FinalCompatibilityReport for {org_name}.\n\n"
                    "═══ PART 1 — FIXED NUMERIC VALUES (copy exactly, do not recalculate) ═══\n"
                    f"  initial_score           = {_state['initial_score']}\n"
                    f"  reviewed_score          = {_state['reviewed_score']}\n"
                    f'  reviewed_classification = "{_state["reviewed_classification"]}"\n'
                    f"  reviewed_dimensions     = {json.dumps(_state['reviewed_dimensions'])}\n"
                    f"  reasoning_breakdown     = {json.dumps(_state.get('reasoning_breakdown', {}))}\n\n"
                    "These values are pre-verified by the scoring and governance pipeline. "
                    "Copy them character-for-character. Never round, never recalculate, never override.\n\n"
                    "═══ PART 2 — NARRATIVE INTELLIGENCE FIELDS ═══\n"
                    "Write these from the CompanyContext and ClientContext in your task context. "
                    "Audience: a sales lead deciding whether to pursue this lead. "
                    "Tone: senior analyst — precise, direct, no filler. State plainly what the "
                    "evidence does not show.\n\n"
                    "STRICT RULE: Do NOT include any scores, decimal numbers, percentages, "
                    "dimension weights, or arrow marks (→) in any narrative field. "
                    "Revenue figures, company size (e.g. '$2B annual revenue', '8,000 employees'), "
                    "and factual business metrics are welcome. Internal pipeline scores are not.\n\n"
                    "principal_company_summary (2-3 sentences):\n"
                    "  Describe the principal company as a commercial actor. What enterprise pain "
                    "does it uniquely solve? Who is its ideal client? What is its competitive "
                    "differentiation — regulatory depth, integration capability, speed, scale? "
                    "What size and type of organisation does it typically serve?\n\n"
                    "target_client_summary (2-3 sentences):\n"
                    "  Describe the target client as a prospective buyer. What is their current "
                    "operational or strategic pressure that might create a need for the principal's "
                    "services? What does their procurement and compliance environment look like? "
                    "What is their financial posture and operational scale?\n\n"
                    "suitability_statement (3-4 sentences):\n"
                    "  The honest commercial assessment in plain business language. Where does "
                    "genuine fit exist between the two companies? Where are the gaps? "
                    "Describe the fit in terms of business reality — e.g. 'the client's immediate "
                    "need for X maps directly to the principal's core capability in Y' or 'the "
                    "client's procurement cycle is unlikely to accommodate the principal's typical "
                    "engagement timeline'. Do not reference scores. Do not use arrows. "
                    "A clear assessment with commercial evidence is more valuable than vague optimism.\n\n"
                    "positioning_note (2-3 sentences):\n"
                    "  Tactical intelligence for the sales team. If classification is 'proceed': "
                    "how should the principal position its offer to this client's specific pain? "
                    "What objections are likely and how should they be pre-empted? "
                    "If 'do_not_proceed': what conditions — growth in size, a regulatory change, "
                    "a new pain point emerging — would make this worth revisiting?\n\n"
                    "═══ PART 3 — VERDICT FIELDS ═══\n"
                    "final_verdict       : 'Proceed' if reviewed_classification == 'proceed', "
                    "else 'Do Not Proceed'\n"
                    "confidence_level    : High if |reviewed_score - 0.6| > 0.15, "
                    "Medium if > 0.05, Low if ≤ 0.05 (i.e. borderline)\n"
                    "confidence_reasoning: One sentence explaining WHY confidence is at that level "
                    "— name the specific commercial factors that are strong or uncertain. "
                    "No scores, no percentages, no decimal numbers.\n"
                    "primary_reason      : One short business phrase naming the single most decisive "
                    "commercial factor — e.g. 'Strong demand alignment with principal's core service' "
                    "or 'Insufficient operational scale for minimum engagement threshold'. "
                    "No scores, no numbers.\n\n"
                    "Output ONE valid Python dict with exactly these 12 keys:\n"
                    "principal_company_summary, target_client_summary, suitability_statement, "
                    "positioning_note, initial_score, reviewed_score, reviewed_classification, "
                    "reviewed_dimensions, reasoning_breakdown, final_verdict, "
                    "confidence_level, confidence_reasoning, primary_reason\n"
                    "No backticks. No prose outside the dict. START WITH { END WITH }"
                ),
                expected_output=(
                    "A single valid Python dict with exactly 12 keys matching FinalCompatibilityReport "
                    "schema. Numeric fields copied exactly from injected values. Narrative fields "
                    "written as senior B2B analyst intelligence — specific, evidence-backed, actionable."
                ),
                output_pydantic=FinalCompatibilityReport,
                agent=reporting_agent,
                context=[task_company, task_client_synthesize],
            )

            budget.check("reporter")
            stage2 = Crew(
                agents=[reporting_agent],
                tasks=[task_report],
                process=Process.sequential,
                verbose=True,
            )
            result = stage2.kickoff()

            if result.pydantic and not result.pydantic.reasoning_breakdown:
                result.pydantic.reasoning_breakdown = _state.get("reasoning_breakdown", {})

            _emit(
                "reporter",
                "reasoning",
                "FinalCompatibilityReport complete — narrative + verdict fields generated",
                "milestone",
            )
            _log_stage("Report Generation — Complete")
            _current_stage = "stage2_complete"

            repo.save_artifact(run_id, "report", result.pydantic.model_dump(mode="json"))

            # ── Stage 3 — Outreach drafting (only for qualified leads) ────────
            outreach_result_json = None
            if _state["reviewed_classification"] == "proceed":
                _current_stage = "stage3_running"
                _set_agent("outreach_strategist")
                _log_stage("Outreach Drafting — Started")
                _emit(
                    "outreach_strategist",
                    "outreach_generation",
                    f"Drafting personalised 3-email outreach sequence for '{org_name}'",
                    "tool_start",
                )

                task_outreach = Task(
                    description=(
                        f"Draft a role-specific outreach sequence for {org_name}.\n\n"
                        "INTELLIGENCE INPUTS — use ALL four, never invent beyond them:\n"
                        f"  principal_company_name    : {principal_company_name}\n"
                        f"  principal_company_summary : {wrap(result.pydantic.principal_company_summary, 'derived_report')}\n"
                        f"  target_client_summary     : {wrap(result.pydantic.target_client_summary, 'derived_report')}\n"
                        f"  suitability_statement     : {wrap(result.pydantic.suitability_statement, 'derived_report')}\n"
                        f"  positioning_note          : {wrap(result.pydantic.positioning_note, 'derived_report')}\n\n"
                        "STEP 1 — Identify exactly 2 decision-maker roles at this organisation.\n"
                        "Choose the roles most likely to feel the pain the principal solves.\n"
                        "Base your choice on the target_client_summary and suitability_statement.\n"
                        "For each role, write a role_rationale (1 sentence) explaining why this "
                        "person is the right entry point for the principal's offer specifically.\n\n"
                        "STEP 2 — For each decision-maker, write exactly 3 emails:\n"
                        "  email_number=1, email_type='intro' (under 100 words):\n"
                        "    Open with a specific pressure that role faces — from target_client_summary.\n"
                        "    Do NOT mention the principal company in the first paragraph.\n"
                        "    End with one low-pressure question that invites a reply.\n\n"
                        "  email_number=2, email_type='follow_up' (under 120 words):\n"
                        "    Reference the pain from Email 1. Introduce ONE capability from "
                        "principal_company_summary that directly addresses it.\n"
                        "    Tailor the capability angle to what that specific role cares about — "
                        "for example, a finance role and an operations role weigh different outcomes.\n"
                        "    End with a soft ask: a resource, a specific question, or a proof point.\n\n"
                        "  email_number=3, email_type='soft_close' (under 80 words):\n"
                        "    Brief and warm. Single low-friction ask.\n"
                        "    Never pitch again. Leave the door open professionally.\n\n"
                        "STEP 3 — Write outreach_strategy: 1-2 sentences for the sales team "
                        "explaining the overall approach — which role to contact first and why, "
                        "and what the key commercial angle is for this specific account.\n\n"
                        "ABSOLUTE RULES:\n"
                        "- Never open any email with 'I hope this email finds you well'.\n"
                        "- Every claim must trace to one of the four intelligence inputs above.\n"
                        "- Two decision-makers, three emails each — exactly 6 emails total.\n"
                        f"- Use org_name='{org_name}', principal_company_name='{principal_company_name}', "
                        f"generated_at='{_now_utc()}'.\n\n"
                        "Output ONE valid JSON object matching the OutreachReport schema exactly.\n"
                        "No backticks. No prose outside the JSON. START WITH { END WITH }"
                    ),
                    expected_output=(
                        "A single valid JSON object matching OutreachReport schema: "
                        "org_name, principal_company_name, generated_at, outreach_strategy, "
                        "and decision_makers (list of 2 DecisionMakerOutreach objects, each with "
                        "role_title, role_rationale, and emails list of 3 OutreachEmail objects "
                        "with subject, body, email_type, email_number)."
                    ),
                    output_pydantic=OutreachReport,
                    agent=outreach_agent,
                    callback=_on_outreach_done,
                )

                budget.check("outreach_strategist")
                stage3 = Crew(
                    agents=[outreach_agent],
                    tasks=[task_outreach],
                    process=Process.sequential,
                    verbose=True,
                )
                outreach_crew_result = stage3.kickoff()

                # Parse OutreachReport — prefer pydantic output, fall back to raw JSON
                try:
                    if hasattr(outreach_crew_result, "pydantic") and outreach_crew_result.pydantic:
                        outreach_report: OutreachReport = outreach_crew_result.pydantic
                        outreach_result_json = outreach_report.model_dump()
                    else:
                        raw_outreach = getattr(
                            outreach_crew_result, "raw", str(outreach_crew_result)
                        )
                        start = raw_outreach.find("{")
                        end = raw_outreach.rfind("}") + 1
                        parsed = json.loads(raw_outreach[start:end]) if start != -1 else None
                        # Validate against schema
                        outreach_report = OutreachReport(**parsed) if parsed else None
                        outreach_result_json = (
                            outreach_report.model_dump() if outreach_report else None
                        )
                except Exception as ex:
                    log_error("outreach_parse", "outreach_strategist", ex, _err_ctx)
                    outreach_result_json = None

                outreach_payload = (
                    outreach_result_json
                    if outreach_result_json
                    else {
                        "org_name": org_name,
                        "principal_company_name": principal_company_name,
                        "generated_at": _now_utc(),
                        "decision_makers": [],
                        "outreach_strategy": "Outreach report could not be parsed — retry the pipeline.",
                    }
                )
                # Always stamp a note so the UI can surface it
                outreach_payload["_note"] = (
                    "DRAFT — Review and personalise all emails before sending. "
                    "All claims are grounded in the compatibility intelligence report."
                )
                repo.save_artifact(run_id, "outreach", outreach_payload)

                _emit(
                    "outreach_strategist",
                    "outreach_generation",
                    "Outreach sequence saved — available via /api/outreach endpoint",
                    "milestone",
                )
                _current_stage = "stage3_complete"

            else:
                # Lead did not qualify — log skip, no outreach drafted
                _log_stage("Outreach Drafting — Skipped (lead did not qualify)")
                _emit(
                    "outreach_strategist",
                    "outreach_generation",
                    f"Outreach skipped — '{org_name}' classified as do_not_proceed",
                    "milestone",
                )
                outreach_result_json = None

            # No CRM push here: a human approves or rejects first (edge/graph.py).
            _current_stage = "awaiting_approval"
            _emit(
                "reporter",
                "approval",
                f"Analysis complete — '{org_name}' is waiting for a human decision",
                "milestone",
            )

            resolved = resolve_errors(run_id)
            if resolved:
                logger.info("%d earlier errors in run %s marked recovered", resolved, run_id)

            pipeline_output = _build_pipeline_output(
                org_name, result.pydantic, _state, outreach_result_json
            )
            pipeline_output["run_id"] = run_id
            repo.save_artifact(run_id, "pipeline", pipeline_output)

            _log_stage("Pipeline — Awaiting approval")
            repo.update_run(run_id, status="awaiting_approval", current_stage="awaiting_approval")
            return pipeline_output

    except Exception as e:
        log_error(_current_stage, "pipeline", e, _err_ctx)
        partial = build_partial_report(org_name, _state, e, _current_stage)
        partial["run_id"] = run_id
        partial["review_status"] = _state.get("review_status")
        partial["review_error"] = _state.get("review_error")
        repo.save_artifact(run_id, "partial_report", partial)
        repo.fail_run(run_id, partial["error_message"], stage="failed")
        return partial

    finally:
        unregister_run(ctx)
        current_run_id.reset(run_token)


if __name__ == "__main__":
    org_name = input("Enter a potential target client: ").strip()
    principal_company_name = input("Enter your principal company name: ").strip()
    main(org_name, principal_company_name)
