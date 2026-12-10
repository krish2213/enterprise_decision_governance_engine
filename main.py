import json
import os
from datetime import datetime, timezone

from crewai import LLM, Agent, Crew, Process, Task
from crewai_tools import MCPServerAdapter
from dotenv import load_dotenv
from mcp import StdioServerParameters

from autogen_bridge import CompatibilityDebateEngine
from config import gemini_api_key, gemini_model
from error_handler import (
    StageCriticalError,
    build_partial_report,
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
from zoho_crm import push_lead_to_zoho

try:
    from crewai.hooks import after_tool_call, before_llm_call, before_tool_call

    HOOKS_AVAILABLE = True
except ImportError:
    HOOKS_AVAILABLE = False

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

_live: dict = {
    "emit_fn": None,
    "set_agent_fn": None,
    "active_agent": None,
    "org_name": None,
}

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
    "CompatibilityDebateEngine": "Governance review — multi-agent debate consensus",
    "push_lead_to_zoho": "CRM lead registration",
    "reasoning": "Agent reasoning cycle",
    "outreach_generation": "Personalised outreach sequence drafting",
}

# ── Tool log — append-only JSONL ───────────────────────────────────────────────
# Uses .jsonl not .json — prevents concurrent-write JSONDecodeError when two
# tools fire simultaneously (e.g. fetch_target_client_info + latest_news).


def _tool_log_path(org: str) -> str:
    return os.path.join(BASE_DIR, f"toollog_{org}.jsonl")


def _append_tool_log_entry(org: str, entry: dict):
    try:
        with open(_tool_log_path(org), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as ex:
        log_error("toollog_write", "pipeline", ex, {"org_name": org})


_pending_tool_starts: dict = {}


if HOOKS_AVAILABLE:

    @before_tool_call
    def _hook_before_tool(context):
        try:
            role = getattr(getattr(context, "agent", None), "role", "") or ""
            agent_id = _ROLE_TO_ID.get(role)
            tool = getattr(context, "tool_name", "unknown_tool")
            now = _now_utc()
            if agent_id:
                _pending_tool_starts[f"{agent_id}:{tool}"] = now
            if _live["emit_fn"] and agent_id:
                if agent_id != _live["active_agent"] and _live["set_agent_fn"]:
                    _live["set_agent_fn"](agent_id)
                _live["emit_fn"](
                    agent_id, tool, f"Initiating: {_TOOL_LABELS.get(tool, tool)}", "tool_start"
                )
        except Exception:
            pass
        return None

    @after_tool_call
    def _hook_after_tool(context):
        try:
            role = getattr(getattr(context, "agent", None), "role", "") or ""
            agent_id = _ROLE_TO_ID.get(role)
            agent_name = _ROLE_TO_NAME.get(role, role)
            tool = getattr(context, "tool_name", "unknown_tool")
            result = str(getattr(context, "tool_result", "") or "")
            now = _now_utc()
            start_key = f"{agent_id}:{tool}"
            time_started = _pending_tool_starts.pop(start_key, now)
            try:
                t0 = datetime.fromisoformat(time_started)
                t1 = datetime.fromisoformat(now)
                duration_ms = int((t1 - t0).total_seconds() * 1000)
            except Exception:
                duration_ms = None
            org = _live.get("org_name")
            if org and agent_id:
                _append_tool_log_entry(
                    org,
                    {
                        "agent_name": agent_name,
                        "tool_name": tool,
                        "time_started": time_started,
                        "time_ended": now,
                        "duration_ms": duration_ms,
                        "tool_output": result,
                    },
                )
            preview = result[:100].replace("\n", " ") + ("…" if len(result) > 100 else "")
            if _live["emit_fn"] and agent_id:
                _live["emit_fn"](
                    agent_id,
                    tool,
                    f"Completed: {_TOOL_LABELS.get(tool, tool)} — {preview}",
                    "tool_end",
                )
        except Exception:
            pass
        return None

    @before_llm_call
    def _hook_before_llm(context):
        try:
            role = getattr(getattr(context, "agent", None), "role", "") or ""
            agent_id = _ROLE_TO_ID.get(role)
            itr = getattr(context, "iterations", "?")
            if _live["emit_fn"] and agent_id:
                if agent_id != _live["active_agent"] and _live["set_agent_fn"]:
                    _live["set_agent_fn"](agent_id)
                _live["emit_fn"](
                    agent_id, "reasoning", f"Analysing context — decision step {itr}", "llm"
                )
        except Exception:
            pass
        return None


def llm() -> LLM:
    """One provider, one key. Model name comes from GEMINI_MODEL (no hard-coded default)."""
    return LLM(model=gemini_model(), max_tokens=3000, temperature=0.0, api_key=gemini_api_key())


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _state_path(org: str) -> str:
    return os.path.join(BASE_DIR, f"state_{org}.json")


def _steps_path(org: str) -> str:
    return os.path.join(BASE_DIR, f"steps_{org}.jsonl")


def _write_state(org: str, state: dict):
    try:
        with open(_state_path(org), "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception as ex:
        log_error("state_write", "pipeline", ex, {"org_name": org})


def _append_step(org: str, entry: dict):
    try:
        with open(_steps_path(org), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception as ex:
        log_error("steps_append", "pipeline", ex, {"org_name": org})


def _read_steps(org: str) -> list:
    steps, path = [], _steps_path(org)
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    s = line.strip()
                    if s:
                        steps.append(json.loads(s))
    except Exception:
        pass
    return steps


def _build_pipeline_output(
    org_name: str, report, state: dict, zoho_result: dict, outreach_result: dict = None
) -> dict:
    score = state["reviewed_score"]
    classification = state["reviewed_classification"]
    zoho_success = zoho_result.get("status") == "success"
    outreach_saved = outreach_result is not None and bool(outreach_result)

    if score >= 0.6:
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
        {"label": f"Score: {score:.2f}", "type": "info"},
        {
            "label": f"Rating: {rating_label}",
            "type": "success"
            if rating_label == "High"
            else "warning"
            if rating_label == "Medium"
            else "neutral",
        },
        {
            "label": "CRM Lead Created" if zoho_success else "CRM Push Failed",
            "type": "success" if zoho_success else "danger",
        },
        {
            "label": "Outreach Drafted" if outreach_saved else "Outreach Skipped",
            "type": "success" if outreach_saved else "neutral",
        },
    ]
    for dim in state.get("reviewed_dimensions", []):
        badges.append({"label": dim.replace("_", " ").title(), "type": "reviewed_dimension"})

    timeline = list(state.get("timeline", []))
    if zoho_success:
        timeline.append({"stage": "Lead pushed to Zoho CRM", "timestamp": _now_utc()})

    return {
        "status": "success",
        "org_name": org_name,
        "generated_at": _now_utc(),
        "ui_message": (
            "Lead successfully evaluated and created in Zoho CRM"
            if zoho_success
            else "Lead evaluated. CRM push failed — report saved locally."
        ),
        "lead": {
            "name": org_name,
            "score": score,
            "rating": rating_label,
            "classification": "Pre-Qualified" if classification == "proceed" else "Not Qualified",
            "crm_lead_id": zoho_result.get("zoho_lead_id"),
        },
        "scores": {
            "initial_score": state["initial_score"],
            "reviewed_score": score,
            "delta": round(score - state["initial_score"], 3),
            "reviewed_dimensions": state.get("reviewed_dimensions", []),
            "reasoning_breakdown": state.get("reasoning_breakdown", {}),
            # Use the actual LLM governance reasoning if available.
            # Fall back to a directional note only if the Reviewer produced no reason.
            "adjustment_note": (
                state.get("adjustment_reason")
                or (
                    "Score adjusted upward after governance review"
                    if score > state["initial_score"]
                    else "Score adjusted downward after governance review"
                    if score < state["initial_score"]
                    else "Score unchanged after governance review"
                )
            ),
        },
        "report_summary": {
            "principal_company_summary": report.principal_company_summary,
            "target_client_summary": report.target_client_summary,
            "suitability_statement": report.suitability_statement,
            "positioning_note": report.positioning_note,
        },
        "badges": badges,
        "crm": {
            "status": zoho_result.get("status"),
            "lead_id": zoho_result.get("zoho_lead_id"),
            "lead_status": zoho_result.get("lead_status"),
            "rating": zoho_result.get("rating"),
            "error": zoho_result.get("error"),
            "ui_message": (
                "Lead successfully created in Zoho CRM"
                if zoho_success
                else f"CRM push failed — {zoho_result.get('error', 'unknown')}. Report saved locally."
            ),
        },
        "timeline": timeline,
        "next_action": next_action,
        "files": {
            "report": f"report_{org_name}.json",
            "state": f"state_{org_name}.json",
            "steps": f"steps_{org_name}.jsonl",
            "zoho": f"zoho_{org_name}.json",
            "pipeline": f"pipeline_{org_name}.json",
            "errors": "error_log.json",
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


def main(org_name: str, principal_company_name: str = ""):

    _state = {
        "current_agent": None,
        "current_stage": "initializing",
        "timeline": [],
        "initial_score": 0.0,
        "reviewed_score": 0.0,
        "reviewed_classification": "",
        "reviewed_dimensions": [],
        "reasoning_breakdown": {},
        "adjustment_reason": "",  # actual LLM governance reasoning — populated by _on_audit_done
    }
    _current_stage = "initializing"

    def _flush():
        _write_state(org_name, _state)

    def _set_agent(agent_id: str):
        _state["current_agent"] = agent_id
        _live["active_agent"] = agent_id
        _flush()

    def _log_stage(label: str):
        _state["current_stage"] = label
        _state["timeline"].append({"stage": label, "timestamp": _now_utc()})
        _flush()

    def _emit(agent_id: str, tool: str, detail: str, kind: str = "tool"):
        _append_step(
            org_name,
            {
                "agent": agent_id,
                "tool": tool,
                "detail": detail,
                "kind": kind,
                "timestamp": _now_utc(),
            },
        )

    _live["emit_fn"] = _emit
    _live["set_agent_fn"] = _set_agent
    _live["active_agent"] = None
    _live["org_name"] = org_name

    def _step_fallback(step_output):
        try:
            agent_id = _live["active_agent"] or "unknown"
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
            pass

    sc = _step_fallback if not HOOKS_AVAILABLE else None

    def _on_company_done(output):
        _emit(
            "company_analyst",
            "retrieve_principal_company_context",
            "CompanyContext built — 8 schema fields mapped from principal intelligence",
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
        _emit(
            "client_synthesizer",
            "retrieve_target_client_internal_docs",
            "ClientContext synthesised — internal signals + web profile + risk data merged",
            "milestone",
        )
        _log_stage("Client Context Synthesis — Complete")
        _set_agent("scorer")
        _log_stage("Compatibility Scoring — Started")

    def _on_compatibility_done(output):
        nonlocal _current_stage
        _current_stage = "compatibility_done"
        try:
            data = (
                output.pydantic.model_dump()
                if (hasattr(output, "pydantic") and output.pydantic)
                else json.loads(getattr(output, "raw", str(output)))
            )
            _state["initial_score"] = data.get("score", 0.0)
            _state["reasoning_breakdown"] = data.get("reasoning_breakdown", {})
            _emit(
                "scorer",
                "calculate_relevance_score",
                f"Compatibility score computed — {_state['initial_score']:.3f} across 6 weighted dimensions",
                "milestone",
            )
            _log_stage("Compatibility Scoring — Complete")
            _set_agent("auditor")
            _log_stage("Governance Audit — Started")
        except Exception as ex:
            log_error("compatibility_callback", "scorer", ex, {"org_name": org_name})

    def _on_audit_done(output):
        nonlocal _current_stage
        _current_stage = "audit_done"
        try:
            data = (
                output.pydantic.model_dump()
                if (hasattr(output, "pydantic") and output.pydantic)
                else json.loads(getattr(output, "raw", str(output)))
            )
            _state["reviewed_score"] = data.get("reviewed_score", _state["initial_score"])
            _state["reviewed_classification"] = data.get("classification", "do_not_proceed")
            _state["reviewed_dimensions"] = data.get("reviewed_dimensions", [])
            # Preserve the actual LLM-generated governance reasoning from the Reviewer agent
            _state["adjustment_reason"] = data.get("adjustment_reason", "")
            _emit(
                "auditor",
                "CompatibilityDebateEngine",
                f"Governance debate concluded — reviewed score: {_state['reviewed_score']:.3f}, "
                f"verdict: {_state['reviewed_classification']}",
                "milestone",
            )
            _log_stage("Governance Audit — Complete")
            _set_agent("reporter")
            _log_stage("Report Generation — Started")
        except Exception as ex:
            log_error("audit_callback", "auditor", ex, {"org_name": org_name})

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
            log_error("outreach_callback", "outreach_strategist", ex, {"org_name": org_name})

    try:
        server_params = StdioServerParameters(
            command="python", args=[os.path.join(BASE_DIR, "mcp_server.py")]
        )
        autogen_tool = CompatibilityDebateEngine()
        print(
            f"[pipeline] hooks={'execution hooks v1.10+' if HOOKS_AVAILABLE else 'step_callback fallback'}"
        )

        with MCPServerAdapter(server_params, connect_timeout=120) as tools:
            company_agent = Agent(
                role="Principal Company Analyst",
                goal=(
                    "Build a precise, commercially grounded CompanyContext profile that captures "
                    "the principal company's unique value proposition, the exact enterprise problems "
                    "it solves, and the deal characteristics it can realistically support — "
                    "so the compatibility scorer can make a defensible go/no-go recommendation."
                ),
                llm=llm(),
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
                    "damaging than a hallucinated one. Output ONLY a valid Python dict matching "
                    "CompanyContext. No commentary, no prose, no backticks."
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
                ),
                llm=llm(),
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
                ),
                llm=llm(),
                tools=tools,
                verbose=True,
                allow_delegation=False,
                step_callback=sc,
            )

            compatibility_scorer = Agent(
                role="Lead Scoring Model",
                goal=(
                    "Compute a rigorous, defensible compatibility score between the principal "
                    "company and the target client that the sales team can use to make a "
                    "confident go/no-go decision, backed by per-dimension evidence."
                ),
                backstory=(
                    "You are a quantitative B2B lead qualification specialist. You operate as the "
                    "scoring engine in this pipeline — your job is precision and reliability, not "
                    "interpretation. The compatibility score you produce will directly determine "
                    "whether this lead is pursued, nurtured, or archived.\n\n"
                    "The calculate_relevance_score tool computes weighted cosine similarity across "
                    "6 dimensions: priority demand alignment, size fit, financial stability, "
                    "regulatory constraints, risk profile, and long-term potential. Each dimension "
                    "is weighted by its commercial importance — priority demand alignment carries "
                    "the most weight (0.4) because a mismatch there means no deal, regardless of "
                    "other signals.\n\n"
                    "Your discipline: pass CompanyContext and ClientContext directly into the tool "
                    "without modification. The tool produces deterministic outputs — do not round, "
                    "interpret, or editorialize the scores. Return the raw CompatibilityResult "
                    "exactly as the tool produced it. A score ≥ 0.6 suggests proceed; below 0.6 "
                    "suggests do not proceed — but the auditor will review this threshold. "
                    "Do not call any other tool. Do not modify scores."
                ),
                llm=llm(),
                tools=tools,
                verbose=True,
                allow_delegation=False,
                step_callback=sc,
            )

            auditor_agent = Agent(
                role="Senior Compatibility Auditor",
                goal=(
                    "Conduct a rigorous semantic governance review of the compatibility score "
                    "to ensure the numerical result reflects the genuine commercial reality — "
                    "catching cases where a dimension is over- or under-weighted given the "
                    "actual strategic context, and returning a refined, defensible final score."
                ),
                llm=llm(),
                backstory=(
                    "You are a senior B2B deal governance officer with deep experience in "
                    "enterprise sales qualification. Your role exists because quantitative scoring "
                    "models can miss nuance — a company might score low on 'size fit' because it "
                    "is an early-stage hypergrowth firm that will double in 12 months, or score "
                    "high on 'regulatory constraints' when the overlap is superficial.\n\n"
                    "You use the CompatibilityDebateEngine to run a multi-agent Reviewer–Scorer "
                    "debate that identifies the single most underweighted or overweighted dimension "
                    "and applies a calibrated adjustment (maximum ±0.1 per dimension). This is not "
                    "a gut-feel override — it is a structured semantic audit that leaves a clear "
                    "audit trail in 'reviewed_dimensions' and 'adjustment_reason'.\n\n"
                    "Call CompatibilityDebateEngine with exactly three arguments:\n"
                    "  company_context — dict with 4 keys: principal_problem_domain, "
                    "principal_company_services, risk_tolerance_profile, long_term_positioning.\n"
                    "  client_context — dict with 4 keys: target_priority_demands, "
                    "target_size_fit, target_risk_profile, target_long_term_potential.\n"
                    "  score_json — the full CompatibilityResult dict from the scorer.\n\n"
                    "Return the tool output exactly as received — no markdown, no extra text, "
                    "no reinterpretation. The AgentResponse you return becomes the final "
                    "reviewed score that the reporting agent uses to make the business case."
                ),
                tools=[autogen_tool],
                verbose=True,
                allow_delegation=False,
                step_callback=sc,
            )

            reporting_agent = Agent(
                role="Final Report Presenter",
                goal=(
                    "Produce a FinalCompatibilityReport that gives the sales team everything "
                    "they need to make a confident, well-evidenced decision on this lead — "
                    "a clear verdict, an honest assessment of fit and misfit, and actionable "
                    "intelligence for the conversation with the client."
                ),
                llm=llm(),
                backstory=(
                    "You are a senior B2B intelligence report writer who has written hundreds of "
                    "enterprise sales qualification reports. You know that a report is only as "
                    "good as its usefulness to the sales team reading it — and sales teams need "
                    "clarity, not hedging.\n\n"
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
                    "Write as a senior analyst speaking directly to a VP of Sales — precise, "
                    "confident, no filler, no hedging, no internal scoring language. "
                    "Output ONE valid Python dict with exactly "
                    "the 12 required keys. No backticks. START WITH { END WITH }"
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
                llm=llm(),
                backstory=(
                    "You are a senior B2B sales strategist with deep experience writing "
                    "enterprise outreach that gets replies. You know that the same message sent "
                    "to a CFO and a VP of Operations will land differently — so you never write "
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
                    "the sales rep changes almost nothing.\n\n"
                    "Output ONE valid JSON object matching this exact structure:\n"
                    "{\n"
                    '  "org_name": "<org_name>",\n'
                    '  "principal_company_name": "<principal_company_name>",\n'
                    '  "generated_at": "<iso_timestamp>",\n'
                    '  "outreach_strategy": "<1-2 sentence framing note for the sales team>",\n'
                    '  "decision_makers": [\n'
                    "    {\n"
                    '      "role_title": "<e.g. VP of Supply Chain>",\n'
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
                ),
                verbose=True,
                allow_delegation=False,
                step_callback=sc,
            )

            task_company = Task(
                description=(
                    "Retrieve the principal company's intelligence profile and map it to the "
                    "CompanyContext schema.\n\n"
                    "STEP 1 — Call 'retrieve_principal_company_context' exactly once.\n\n"
                    "STEP 2 — Map the retrieved content to each field with precision:\n"
                    "  principal_problem_domain     : The specific enterprise pain this company "
                    "addresses. Be narrow and specific — not 'supply chain compliance' but "
                    "'frozen protein import inspection compliance for multi-country exporters'.\n"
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
                    "RULES: Set missing fields to 'not_available'. Never invent. "
                    "Output ONLY a valid Python dict with exactly these 8 keys. No backticks."
                ),
                expected_output=(
                    "Valid Python dict strictly matching CompanyContext schema — 8 fields, "
                    "each populated with a precise signal phrase or 'not_available'."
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
                    "Output EXACTLY ONE valid JSON object with these 6 keys. "
                    "No duplicate structures. No extra keys. No backticks. No prose."
                ),
                expected_output=(
                    "A single valid JSON object with exactly 6 fields matching ClientContext schema. "
                    "Each field populated with a precise intelligence phrase or 'not_available'."
                ),
                output_pydantic=ClientContext,
                agent=target_client_synthesizer,
                context=[task_client_collect],
                callback=_on_client_synth_done,
            )

            task_compatibility = Task(
                description=(
                    "Compute the B2B compatibility score between the principal company and the "
                    "target client.\n\n"
                    "STEP 1 — Take the CompanyContext output from the Principal Company Analyst "
                    "(available in your context from the previous task).\n"
                    "STEP 2 — Take the ClientContext output from the Client Context Synthesizer "
                    "(available in your context from the previous task).\n"
                    "STEP 3 — Pass BOTH dicts EXACTLY as received into 'calculate_relevance_score'. "
                    "Do not modify, subset, or reformat either dict before passing.\n"
                    "STEP 4 — Return the raw tool output unchanged.\n\n"
                    "The tool computes weighted cosine similarity across 6 dimensions:\n"
                    "  target_priority_demands (weight 0.40) — highest weight: demand-service fit\n"
                    "  target_size_fit         (weight 0.20) — operational scale alignment\n"
                    "  target_financial_stability  (0.10) — financial health of the client\n"
                    "  target_regulatory_constraints (0.10) — regulatory overlap\n"
                    "  target_risk_profile     (weight 0.10) — risk posture compatibility\n"
                    "  target_long_term_potential  (0.10) — strategic partnership value\n\n"
                    "Output ONLY the raw tool result — a dict with exactly 4 keys:\n"
                    "  score              : float — overall weighted compatibility score (0–1)\n"
                    "  proceed            : bool  — True if score ≥ 0.6\n"
                    "  reasoning_breakdown: dict  — per-dimension cosine similarity and weights\n"
                    "  decision_note      : str   — brief rationale\n"
                    "No extra text. No backticks. Do not call any other tool."
                ),
                expected_output=(
                    "Valid Python dict matching CompatibilityResult schema: score (float), "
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
                    "Conduct a semantic governance review of the compatibility score and return "
                    "a calibrated, audited AgentResponse.\n\n"
                    "CONTEXT: The quantitative scorer produces a weighted similarity score, but "
                    "numerical models can miss commercial nuance. Your job is to identify the "
                    "single dimension that is most likely mis-weighted given the strategic context, "
                    "and apply a calibrated adjustment via the CompatibilityDebateEngine.\n\n"
                    "STEP 1 — Call 'CompatibilityDebateEngine' with exactly these three arguments:\n"
                    "  company_context — dict with exactly 4 keys extracted from CompanyContext:\n"
                    "    principal_problem_domain, principal_company_services, "
                    "risk_tolerance_profile, long_term_positioning\n"
                    "  client_context — dict with exactly 4 keys extracted from ClientContext:\n"
                    "    target_priority_demands, target_size_fit, "
                    "target_risk_profile, target_long_term_potential\n"
                    "  score_json — the full CompatibilityResult dict from the scorer\n\n"
                    "STEP 2 — The engine runs a Reviewer–Scorer multi-agent debate internally. "
                    "The Reviewer identifies the most underweighted or overweighted dimension. "
                    "The Scorer applies a calibrated adjustment (maximum ±0.1 per dimension). "
                    "The result is a reviewed score that reflects both quantitative fit and "
                    "qualitative commercial judgment.\n\n"
                    "STEP 3 — Return the tool output EXACTLY as received as a dict with 5 keys:\n"
                    "  base_score          : float — original score before review\n"
                    "  reviewed_score      : float — adjusted score after governance review\n"
                    "  classification      : str   — 'proceed' (≥0.6) or 'do_not_proceed' (<0.6)\n"
                    "  adjustment_reason   : str   — which dimension was adjusted and why\n"
                    "  reviewed_dimensions : list  — dimension keys that were reviewed\n"
                    "No markdown. No extra commentary. No backticks."
                ),
                expected_output=(
                    "Valid JSON dict with 5 fields: base_score (float), reviewed_score (float), "
                    "classification (str: 'proceed' or 'do_not_proceed'), "
                    "adjustment_reason (str), reviewed_dimensions (list of str)."
                ),
                output_pydantic=AgentResponse,
                agent=auditor_agent,
                context=[task_company, task_client_synthesize, task_compatibility],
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
            _current_stage = "stage1_complete"

            if not _state["reviewed_classification"]:
                raise StageCriticalError("Audit stage produced no classification.")
            if _state["reviewed_score"] == 0.0 and _state["initial_score"] == 0.0:
                raise StageCriticalError("Both scores are 0 — compatibility scorer likely failed.")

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
                    "Audience: a VP of Sales reading this to decide whether to pursue this lead. "
                    "Tone: senior analyst — precise, direct, no filler, no hedging.\n\n"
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

            with open(
                os.path.join(BASE_DIR, f"report_{org_name}.json"), "w", encoding="utf-8"
            ) as f:
                f.write(result.pydantic.model_dump_json(indent=2))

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
                        f"  principal_company_summary : {result.pydantic.principal_company_summary}\n"
                        f"  target_client_summary     : {result.pydantic.target_client_summary}\n"
                        f"  suitability_statement     : {result.pydantic.suitability_statement}\n"
                        f"  positioning_note          : {result.pydantic.positioning_note}\n\n"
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
                        "a CFO cares about cost, a VP Ops cares about reliability, etc.\n"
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
                    log_error("outreach_parse", "outreach_strategist", ex, {"org_name": org_name})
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
                with open(
                    os.path.join(BASE_DIR, f"outreach_{org_name}.json"), "w", encoding="utf-8"
                ) as f:
                    json.dump(outreach_payload, f, indent=2)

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

            _current_stage = "zoho_push"
            _emit(
                "reporter",
                "push_lead_to_zoho",
                f"Initiating CRM lead registration for '{org_name}'",
                "tool_start",
            )
            _log_stage("CRM Lead Push — Started")

            zoho_result = push_lead_to_zoho(
                org_name=org_name,
                report=result.pydantic,
                score=_state["reviewed_score"],
                classification=_state["reviewed_classification"],
            )
            with open(os.path.join(BASE_DIR, f"zoho_{org_name}.json"), "w", encoding="utf-8") as f:
                json.dump(zoho_result, f, indent=2)

            resolved = resolve_errors(org_name)
            if resolved:
                print(f"[pipeline] {resolved} prior errors marked recovered for '{org_name}'.")

            pipeline_output = _build_pipeline_output(
                org_name, result.pydantic, _state, zoho_result, outreach_result_json
            )
            with open(
                os.path.join(BASE_DIR, f"pipeline_{org_name}.json"), "w", encoding="utf-8"
            ) as f:
                json.dump(pipeline_output, f, indent=2)

            _log_stage("Pipeline — Complete")
            return pipeline_output

    except Exception as e:
        log_error(_current_stage, "pipeline", e, {"org_name": org_name})
        partial = build_partial_report(org_name, _state, e, _current_stage)
        with open(
            os.path.join(BASE_DIR, f"partial_report_{org_name}.json"), "w", encoding="utf-8"
        ) as f:
            json.dump(partial, f, indent=2)
        return partial


if __name__ == "__main__":
    org_name = input("Enter a potential target client: ").strip()
    principal_company_name = input("Enter your principal company name: ").strip()
    main(org_name, principal_company_name)
