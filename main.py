import json
import logging
import os
import sys
import time
from dataclasses import replace
from datetime import datetime

from crewai import LLM, Agent, Crew, Process, Task
from dotenv import load_dotenv
from mcp import StdioServerParameters

from config import (
    ConfigError,
    check_required,
    crew_verbose,
    gemini_api_key,
    gemini_model,
    groq_settings,
    research_enabled,
    review_debate_enabled,
    writer_seconds,
    writer_settings,
)
from edge import result_view, stop
from edge.activity import disputed_kinds, found_by_tool
from edge.calls import Problem
from edge.contacts import contacts_for_run
from edge.crosscheck import CHECKED, CROSS_CHECK_SECONDS, NOT_CHECKED, cross_check
from edge.db import database_url
from edge.endings import end_failed
from edge.errors import safe_message
from edge.failures import AI_DOWN, agent_of, failure_of, mark, plain_text
from edge.groq import GroqAsk, VerdictCache
from edge.llm_budget import (
    LlmBudget,
    UnreadableReply,
    budgeted_ask,
    is_json_object,
    json_object,
    readable_guardrail,
    wrap_llm,
)
from edge.mcp_tools import McpToolServer
from edge.needs import (
    build_need_matrix,
    counts_text,
    drop_items,
    evidence_summary,
    label_needs,
    make_need_retry,
)
from edge.our_words import NAMES_RULE
from edge.outcome import PURSUE, QUALIFY, decide
from edge.outreach import (
    DRAFT_NOTE,
    NOT_GENERATED,
    outreach_evidence,
    outreach_problems,
)
from edge.progress import research_step_fields, research_step_text
from edge.prompts import CONTEXT_NOTE_RULE, NEED_MATCH_RULES, NEED_RULES, SERVICE_RULES
from edge.public_view import cross_check_counts
from edge.repository import get_repository
from edge.research import RESERVE_AFTER, Tools, added_items, research_step, unconfirmed_needs
from edge.review import review
from edge.run_context import RunContext, lookup, now_utc, register, unregister_run
from edge.search import SerperClient, SerperPageReader, collected_links
from edge.sources import document_block, register_sources
from edge.tool_env import tool_server_env
from edge.tool_limits import ToolTimeout, limit_tool_time, tool_timeout_seconds
from edge.untrusted import UNTRUSTED_NOTICE, wrap
from edge.writers import Writers, write_all
from error_handler import (
    StageCriticalError,
    current_run_id,
    log_error,
)
from model_schemas import (
    ApproverNote,
    ClientContext,
    CompanyContext,
    ExecutiveReport,
    NeedMatchResult,
    OutreachReport,
)
from rag.doc_retriever import (
    CLIENT_QUERY,
    PRINCIPAL_QUERY,
    retrieve_client_context,
    retrieve_context,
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
    "need_matrix": "Need matrix — every cited item verified",
    "outcome": "Qualification outcome — six ordered rules",
    "review": "Review — Advocate, Skeptic and arbiter",
    "approver_note": "Approver note",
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
                found_by_tool(ctx.repo, ctx.run_id, tool),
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


# Each structured agent's output model: a reply that does not hold it is never cached.
_OUTPUT_MODELS = {
    "company_analyst": CompanyContext,
    "client_synthesizer": ClientContext,
    "scorer": NeedMatchResult,
    "auditor": ApproverNote,
    "reporter": ExecutiveReport,
    "outreach_strategist": OutreachReport,
}


def llm(budget: LlmBudget = None) -> LLM:
    """One provider, one key. Model name comes from GEMINI_MODEL (no hard-coded default).
    With a budget, every call is counted per node and run, cached, retried with
    backoff and stopped when the daily budget is nearly spent.

    No temperature/top_k/top_p: the Flash-Lite model ignores them, so output is not
    repeatable between live calls. Repeatability comes only from the response cache
    (same model, prompt and input) and from recomputing scores in Python."""
    instance = _gemini_llm()
    if budget is None:
        return instance
    return wrap_llm(instance, budget, _node_for, models=_OUTPUT_MODELS)


def _gemini_llm() -> LLM:
    return LLM(model=gemini_model(), max_tokens=3000, api_key=gemini_api_key())


_now_utc = now_utc

# Review outcomes that let the run continue. "failed" (or anything unknown) stops it.
REVIEW_OK_STATUSES = ("completed", "disabled", "skipped")
# Outreach is drafted only where talking to the client is the next step.
OUTREACH_OUTCOMES = (PURSUE, QUALIFY)


def _audit_after_research(repo, run_id: str, research: dict, cc: dict, outcome: dict) -> None:
    """Audit events once research is over: what it did, the claims the cross-check
    confirmed and rejected, and the final outcome with its rule. Counts, statuses and
    code-written text only; never document or page text."""
    from edge.public_view import cross_check_counts

    usage = research.get("usage") or {}
    repo.add_audit(run_id, "research_summary", "", {
        "status": research.get("status"),
        "reason": safe_message(research.get("reason") or "") or None,
        "searches": usage.get("searches"),
        "page_reads": usage.get("page_reads"),
        "findings_added": len(research.get("added") or []),
        "outcome_before": research.get("outcome_before"),
        "outcome_after": research.get("outcome_after"),
    })  # fmt: skip
    repo.add_audit(run_id, "cross_check_summary", "",
                   {"check_status": cc.get("check_status")} | (cross_check_counts(cc) or {}))  # fmt: skip
    repo.add_audit(run_id, "final_outcome", "",
                   {"outcome": outcome.get("outcome"), "rule": outcome.get("rule")})  # fmt: skip


def _build_pipeline_output(
    org_name: str, report: dict, state: dict, outreach_result: dict = None, run_id: str = None
) -> dict:
    """The run's summary at the approval step. The outcome is decided by code (decision
    0012); the CRM section says the push waits for a human decision, and edge/graph.py
    updates it after approve or reject."""
    outcome = state.get("outcome") or {}
    name = outcome.get("outcome")
    outreach_saved = outreach_result is not None and bool(outreach_result)
    # Drafting was tried but every draft was rejected: shown as such, never as skipped.
    outreach_error = None if outreach_saved else state.get("outreach_error")
    counts = outcome.get("counts") or {}
    badges = [
        {"label": name or "No outcome", "type": "outcome"},
        {"label": f"Rule {outcome.get('rule')}", "type": "info"},
        {
            "label": f"{counts.get('direct', 0)} direct, {counts.get('partial', 0)} partial, "
            f"{counts.get('none', 0)} none, {counts.get('unknown', 0)} unknown",
            "type": "info",
        },
        {
            "label": state.get("check_status") or NOT_CHECKED,
            "type": "success" if state.get("check_status") == CHECKED else "warning",
        },
        {"label": "Awaiting approval", "type": "warning"},
        {
            "label": "Outreach Drafted"
            if outreach_saved
            else ("Outreach could not be generated" if outreach_error else "Outreach Skipped"),
            "type": "success" if outreach_saved else ("warning" if outreach_error else "neutral"),
        },
    ]
    if outcome.get("disputed"):
        badges.append({"label": f"{len(outcome['disputed'])} disputed", "type": "warning"})
    return {
        "status": "success",
        "org_name": org_name,
        "generated_at": _now_utc(),
        "ui_message": "Lead evaluated. Approve or reject it before any CRM push.",
        "rubric_version": outcome.get("rubric_version"),
        "outcome": outcome,
        "initial_outcome": state.get("initial_outcome"),
        "need_counts": counts,
        "evidence": state.get("evidence"),
        "review": {
            "status": state.get("review_status"),
            "summary": state.get("review_summary"),
            "disputed": outcome.get("disputed", []),
        },
        # The Groq cross-check's status; never "passed" when it did not run (decision 0012).
        "check_status": state.get("check_status") or NOT_CHECKED,
        "check_reason": state.get("check_reason"),
        "approver_note": state.get("approver_note"),
        "lead": {"name": org_name, "outcome": name, "crm_lead_id": None},
        "report_summary": {
            k: (report or {}).get(k)
            for k in (
                "principal_company_summary",
                "target_client_summary",
                "suitability_statement",
                "positioning_note",
            )
        },
        "badges": badges,
        "crm": {
            "status": "awaiting_approval",
            "lead_id": None,
            "error": None,
            "ui_message": "Waiting for a human decision. The lead is pushed only after approval.",
        },
        "timeline": list(state.get("timeline", [])),
        "next_action": (outcome.get("rule_text") or "") + " A human approves or rejects next.",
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
        "outreach": {
            "drafted": outreach_saved,
            "skipped": not outreach_saved and not outreach_error,
            "failed": bool(outreach_error),
            "error": outreach_error,
            "skip_reason": None
            if outreach_saved or outreach_error
            else f"Outcome is {name}: outreach is drafted only for {' or '.join(OUTREACH_OUTCOMES)}",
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
            # This run's own outreach, never the company's latest (owner, 2026-12-26).
            "fetch_url": f"/api/runs/{run_id}/outreach" if outreach_saved and run_id else None,
        },
    }


def main(org_name: str, principal_company_name: str = "", run_id: str = None, repo=None):
    """Run the 7-agent pipeline for one run. All state is stored under run_id."""
    check_required()  # one clear error naming every missing setting, before any agent
    repo = repo or get_repository()
    if run_id is None:
        run_id = repo.create_run(org_name, principal_company_name)
    repo.start_run(run_id)
    repo = repo.live(run_id)  # once the run has ended, a late step or result changes nothing
    ctx = RunContext(run_id, org_name, repo)
    _state = ctx.state
    _current_stage = "initializing"
    run_token = current_run_id.set(run_id)
    _set_agent, _log_stage, _emit = ctx.set_agent, ctx.log_stage, ctx.emit
    _stopped = {"status": "stopped", "run_id": run_id, "org_name": org_name}
    _err_ctx = {"org_name": org_name, "run_id": run_id}
    budget = LlmBudget(repo, run_id)

    def _on_tool_timeout(tool_name: str, message: str) -> None:
        # Record the failure and refuse further LLM calls; the run fails after the stage.
        exc = ToolTimeout(message)
        mark(exc, agent=agent_of(ctx.active_agent))
        entry = log_error("tool_timeout", ctx.active_agent or tool_name, exc, _err_ctx, repo=repo)
        _stop_with["tool"] = exc
        _state["tool_failure"] = message
        budget.abort(message, entry["error_id"])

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
    _stop_with: dict[str, Exception] = {}  # why the run stops after stage 1

    def _readable(model, label: str, agent_id: str, then=None):
        # The first unreadable reply is recorded too, and marked recovered if the second reads.
        problem = Problem(repo, run_id, "ai_reply", agent_id)
        return readable_guardrail(model, label, then=then, problem=problem)

    def _output_dict(output, stage: str, agent: str | None = None) -> dict:
        """The task's output as a dict. An unreadable one is logged and recorded in
        `_state["unreadable"]`, so the run stops after the stage instead of going on with
        empty data (owner, 2026-12-26)."""
        if output is None:  # the task produced nothing; the caller fails the stage
            return {}
        try:
            if getattr(output, "pydantic", None):
                return output.pydantic.model_dump(mode="json")
            data = json_object(getattr(output, "raw", str(output)))
            if data is None:
                raise ValueError("the reply holds no JSON object")
            return data
        except Exception as ex:
            exc = UnreadableReply(
                f"The {agent or stage}'s reply could not be read. The run was stopped."
            )
            exc.__cause__ = ex
            agent_id = _ROLE_TO_ID.get(agent)
            mark(exc, agent=agent_id)
            log_error(stage, agent_id or "pipeline", exc, _err_ctx, repo=repo)
            _stop_with.setdefault("unreadable", exc)
            _state.setdefault("unreadable", agent or stage)
            return {}

    _notes: dict[str, str] = {}  # what each agent found, for the writers

    def _note(agent: str, data: dict) -> None:
        text = " ".join(str(data.pop("context_note", None) or "").split())
        if text:
            _notes[agent] = text[:400]

    def _writer_gemini(outcome_name: str, left: float):
        """The writers' fallback: one try, no wait past their time limit, and never one of
        the calls the outreach step needs."""
        reserve = RESERVE_AFTER if outcome_name in OUTREACH_OUTCOMES else 0
        if budget.remaining() - budget.config.safety_margin <= reserve:
            return None
        if budget.google_limit_hit():
            return None
        end = time.monotonic() + left

        def pause(seconds: float) -> None:
            if time.monotonic() + seconds > end:
                raise TimeoutError("The writers have no time left to wait for Gemini.")
            stop.wait(repo, run_id, seconds)

        quick = LlmBudget(repo, run_id, config=replace(budget.config, waits=()), sleep=pause)
        return budgeted_ask(_gemini_llm(), quick, valid=is_json_object)

    def _write_lines(outcome_name: str) -> None:
        """The Result page's lines (decision 0021). Without them, or for a part that could
        not be written, the page shows plain lines made by code."""
        try:
            settings = writer_settings()
            if settings is None:
                return
            view = result_view.load(repo, repo.get_run(run_id))
            writers = Writers(
                settings,
                repo,
                run_id,
                gemini=lambda left: _writer_gemini(outcome_name, left),
                seconds=writer_seconds(),
            )
            lines = write_all(writers, view, org_name, principal_company_name, _notes)
            repo.save_artifact(run_id, result_view.LINES, lines)
        except Exception as ex:  # recorded; the analysis goes on
            log_error("writers", "writers", ex, _err_ctx, repo=repo)

    def _on_company_done(output):
        _contexts["company"] = _output_dict(
            output, "company_context_parse", "Principal Company Analyst"
        )
        _note("company_analyst", _contexts["company"])
        # The scoring tool reads this stored copy; it never takes contexts from an agent.
        repo.save_artifact(run_id, "company_context", _contexts["company"])
        _emit(
            "company_analyst",
            "company_context",
            "CompanyContext built — fields, services and limits with cited sentences",
            "milestone",
            {
                "services": len(_contexts["company"].get("services") or []),
                "certificates": sum(
                    c.get("kind") == "held" for c in _contexts["company"].get("credentials") or []
                ),
            },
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
        _contexts["client"] = _output_dict(
            output, "client_context_parse", "Client Context Synthesizer"
        )
        _note("client_synthesizer", _contexts["client"])
        repo.save_artifact(run_id, "client_context", _contexts["client"])
        _emit(
            "client_synthesizer",
            "client_context",
            "ClientContext synthesised — internal signals + web profile + risk data merged",
            "milestone",
        )
        _log_stage("Client Context Synthesis — Complete")
        _set_agent("scorer")
        _log_stage("Need Matching — Started")

    def _on_need_retry():
        _state["need_retry"] = True
        _emit(
            "client_synthesizer",
            "need_retry",
            "No client need verified although client sources exist; asking the Synthesizer once more",
            "warning",
            {},
        )

    def _decide(
        matrix: dict, disputed: set[str] | None = None, confirmed: set[str] | None = None
    ) -> dict:
        # The six ordered rules (decision 0012), from the verified matrix only. A check
        # is unknown only when its sources failed or were never collected, so the run's
        # collected source kinds and failed fetch stages are passed in.
        return decide(
            matrix,
            source_kinds={sid.split(":", 1)[0] for sid in repo.list_sources(run_id)},
            failed_stages={e["stage"] for e in repo.list_errors(run_id)},
            disputed=disputed,
            confirmed=confirmed,
        )

    def _cross_check(
        matrix: dict, result_review: dict, outcome: dict | None = None, previous: dict | None = None
    ) -> dict:
        settings, unavailable = None, None
        try:
            settings = groq_settings()
        except ConfigError as e:
            unavailable = f"Groq settings are invalid: {e}"
        if settings is None and unavailable is None:
            missing = [n for n in ("GROQ_API_KEY", "GROQ_MODEL") if not os.getenv(n, "").strip()]
            unavailable = f"{' and '.join(missing)} not set on the server."
        # Each pass has CROSS_CHECK_SECONDS; claims not judged by then stay unchecked, and
        # an unchecked claim is never confirmed (owner, 2026-12-26).
        deadline = time.monotonic() + CROSS_CHECK_SECONDS
        ask = GroqAsk(settings, repo, run_id, deadline=deadline) if settings else None

        def on_problem(exc: Exception, recovered: bool) -> None:
            entry = log_error("cross_check", "cross_check", exc, _err_ctx, repo=repo)
            if recovered and entry["error_id"] is not None:
                repo.resolve_error(entry["error_id"])

        try:
            return cross_check(
                matrix,
                outcome or _state["outcome"],
                result_review,
                repo.list_sources(run_id),
                model=settings.model if settings else None,
                ask=ask,
                prompt_tokens=ask.prompt_tokens if ask else 0,
                cache=VerdictCache(repo),
                unavailable=unavailable,
                previous=previous,
                org=org_name,
                seconds_left=lambda: deadline - time.monotonic(),
                on_problem=on_problem,
            ).model_dump()
        except Exception as ex:  # a bug here must still read as not cross-checked
            log_error("cross_check", "cross_check", ex, _err_ctx, repo=repo)
            return {
                "check_status": NOT_CHECKED,
                "reason": f"The cross-check raised an error: {type(ex).__name__}.",
                "rejected_items": list((previous or {}).get("rejected_items") or []),
                "dropped_challenges": [],
                "dropped_items": [],
                "disputed": sorted(
                    set(result_review.get("disputed") or [])
                    | set((previous or {}).get("rejected_items") or [])
                ),
                "confirmed": [],
            }

    def _drop_not_about_company(matrix: dict, result_cc: dict) -> dict:
        """Requirements and regulations from a public page that the cross-check rejected
        are not this company's: left out of the rules and recorded as dropped (owner,
        2026-12-26). The matrix is saved again when anything is dropped."""
        if not result_cc.get("dropped_items"):
            return matrix
        matrix = drop_items(matrix, result_cc["dropped_items"])
        repo.save_artifact(run_id, "need_matrix", matrix)
        _state["need_matrix"] = matrix
        _state["evidence"] = evidence_summary(matrix)
        return matrix

    def _emit_cross_check(cc: dict) -> None:
        _emit(
            "cross_check",
            "cross_check",
            f"{cc['check_status']}: {cc['reason']}",
            "milestone" if cc["check_status"] == CHECKED else "warning",
            {"status": cc["check_status"]} | (cross_check_counts(cc) or {}),
        )

    def _research_tools() -> Tools:
        searcher = SerperClient(repo=repo, run_id=run_id)
        reader = SerperPageReader(repo=repo, run_id=run_id)

        def read_docs(query: str) -> list[dict]:
            texts = retrieve_context(query, run_id=run_id, repo=repo)
            unique = list(dict.fromkeys(t.replace("\n", " ") for t in texts))
            return register_sources("principal_doc", unique, run_id, repo)

        return Tools(
            search=lambda q, kind, num: searcher.search(q, kind=kind, num=num, node="researcher"),
            read_page=lambda url: reader.read(url, node="researcher"),
            read_docs=read_docs,
            store_page=lambda text: register_sources("research_page", [text], run_id, repo)[0],
            collected=lambda: collected_links(repo, run_id),
        )

    def _on_research_step(step: dict) -> None:
        # Code-built: action, item, query or public URL, a refusal or the check's one-word
        # answer. Never page text or the check's reason (safe live events, 2026-12-27).
        _emit("researcher", step.get("action") or "step", research_step_text(step)[1][:400],
              "research", research_step_fields(step))  # fmt: skip

    def _on_research_error(stage: str, exc: Exception) -> None:
        log_error(stage, "researcher", exc, _err_ctx, repo=repo)

    def _store_outcome(result: dict) -> None:
        repo.save_artifact(run_id, "outcome", result)
        _state["outcome"] = result
        _emit(
            "scorer",
            "outcome",
            f"Outcome: {result['outcome']} (rule {result['rule']}: {result['reason']}); "
            f"{len(result['gaps'])} gap(s)",
            "milestone",
        )

    def _on_match_done(output):
        nonlocal _current_stage
        _current_stage = "matching_done"
        if _state.get("unreadable"):
            return  # no outcome from unreadable context; the run stops after stage 1
        try:
            # Code verifies every cited need, service, fact, limit and timing signal and
            # the Scorer's labels, then decides the outcome; agents never set it.
            matrix = build_need_matrix(
                _contexts.get("company", {}),
                _contexts.get("client", {}),
                (scored := _output_dict(output, "scorer_output_parse", "Lead Scoring Model")).get(
                    "need_matches"
                )
                or [],
                repo.list_sources(run_id),
                requirement_checks=scored.get("requirement_checks") or [],
                org=org_name,
            )
            _note("scorer", scored)
            repo.save_artifact(run_id, "need_matrix", matrix)
            _state["need_matrix"] = matrix
            _state["evidence"] = evidence_summary(matrix)
            _emit("scorer", "need_matrix", f"Need matrix: {counts_text(matrix)}", "milestone",
                  {"needs": len(matrix.get("needs") or [])})  # fmt: skip
            result = _decide(matrix)
            _state["initial_outcome"] = result
            _store_outcome(result)
            _log_stage("Need Matching — Complete")
        except Exception as ex:  # the run fails after stage 1 (no outcome), never silently
            log_error("need_matching", "scorer", ex, _err_ctx, repo=repo)
            _stop_with["matching"] = ex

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
            log_error("outreach_callback", "outreach_strategist", ex, _err_ctx, repo=repo)

    try:
        # Per-run settings for the tool subprocess: errors, usage and client-document
        # retrieval are scoped to this run; keys and settings are passed explicitly
        # because the subprocess starts with a cleaned environment.
        mcp_env = tool_server_env(run_id, database_url())
        server_params = StdioServerParameters(
            command=sys.executable, args=[os.path.join(BASE_DIR, "mcp_server.py")], env=mcp_env
        )
        # The review runs as a code step after stage 1 (decision 0012), not as an agent
        # tool, so it never depends on a model choosing to call it (live run 819f9348).
        # Advocate and Skeptic calls go through the same budget as the agents.
        review_debate = review_debate_enabled()
        # Replies that are not a JSON object are never cached (independent review).
        review_ask = (
            budgeted_ask(_gemini_llm(), budget, valid=is_json_object) if review_debate else None
        )
        # The Researcher (decision 0014): same key, same budget, its own node names.
        research_on = research_enabled()
        # CrewAI's verbose output prints prompts and client details: off unless asked for.
        verbose = crew_verbose()
        research_ask = (
            budgeted_ask(_gemini_llm(), budget, valid=is_json_object) if research_on else None
        )
        print(
            f"[pipeline] hooks={'execution hooks v1.10+' if HOOKS_AVAILABLE else 'step_callback fallback'}"
        )

        # Said in every task whose text people read.
        _names = (
            f"The prospect is {org_name}. "
            + (
                f"The selling company is {principal_company_name}. "
                if principal_company_name
                else ""
            )
            + NAMES_RULE
        )
        with McpToolServer(server_params, connect_timeout=120) as mcp_tools:
            tool_limit = tool_timeout_seconds()
            tools = limit_tool_time(mcp_tools, tool_limit, _on_tool_timeout)
            # The principal's and the client's documents are read by code and put in the
            # tasks, so they never depend on a model calling a tool (live run 6c121557: the
            # Synthesizer never read the uploaded client document).
            try:
                principal_docs = document_block(
                    "principal_doc",
                    retrieve_context(PRINCIPAL_QUERY, run_id=run_id, repo=repo),
                    run_id,
                    repo,
                )
                client_docs = document_block(
                    "client_doc",
                    retrieve_client_context(CLIENT_QUERY, run_id=run_id, repo=repo),
                    run_id,
                    repo,
                )
            except Exception as ex:
                log_error("documents", "pipeline", ex, _err_ctx, repo=repo)
                raise StageCriticalError(
                    f"The documents could not be read: {type(ex).__name__}."
                ) from ex
            _emit(
                "company_analyst",
                "documents",
                f"Documents read by code: principal {'yes' if principal_docs else 'none indexed'}, "
                f"client {'yes' if client_docs else 'none uploaded'}",
                "milestone",
                {"documents": bool(principal_docs), "prospect_documents": bool(client_docs)},
            )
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
                tools=[],
                verbose=verbose,
                allow_delegation=False,
                max_retry_limit=0,  # retries are ours (edge/calls.py), never the whole task again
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
                verbose=verbose,
                allow_delegation=False,
                max_retry_limit=0,  # retries are ours (edge/calls.py), never the whole task again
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
                    "1. Internal document signals (the client documents in your task) are "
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
                    "Output exactly ONE valid JSON object with the 6 text keys plus 'needs', "
                    "'facts', 'timing_signals' and 'context_note'. No duplicate structures, no extra keys, no "
                    "backticks, no prose." + "\n\n" + UNTRUSTED_NOTICE
                ),
                llm=llm(budget),
                tools=[],
                verbose=verbose,
                allow_delegation=False,
                max_retry_limit=0,  # retries are ours (edge/calls.py), never the whole task again
                step_callback=sc,
            )

            compatibility_scorer = Agent(
                role="Lead Scoring Model",
                goal=(
                    "Label every client need against the principal's services — Direct, "
                    "Partial, None or Unknown — with a one-line reason, in one answer."
                ),
                backstory=(
                    "You are a B2B lead qualification specialist. You match what the client "
                    "needs to what the principal actually offers, need by need, and you are "
                    "strict about stated figures: a service that covers fewer locations, markets "
                    "or days than a need states is not a Direct match. You do not score and you "
                    "do not decide whether to pursue the lead: code verifies your labels and "
                    "applies fixed rules. You use no tools." + "\n\n" + UNTRUSTED_NOTICE
                ),
                llm=llm(budget),
                tools=[],
                verbose=verbose,
                allow_delegation=False,
                max_retry_limit=0,  # retries are ours (edge/calls.py), never the whole task again
                step_callback=sc,
            )

            auditor_agent = Agent(
                role="Senior Compatibility Auditor",
                goal=(
                    "Write the note a human approver reads before deciding: a clear verdict, the "
                    "strongest evidence for it, and the one open point that matters most."
                ),
                llm=llm(budget),
                backstory=(
                    "You are a senior B2B deal governance officer. The outcome is given to you "
                    "and you never change it. Your note takes a clear position in direct business "
                    "language, states proven facts plainly, and is careful only about what is "
                    "really unproven. You use no tools." + "\n\n" + UNTRUSTED_NOTICE
                ),
                tools=[],
                verbose=verbose,
                allow_delegation=False,
                max_retry_limit=0,  # retries are ours (edge/calls.py), never the whole task again
                step_callback=sc,
            )

            reporting_agent = Agent(
                role="Final Report Presenter",
                goal=(
                    "Produce a short executive report that gives the sales team an honest "
                    "assessment of fit and misfit, and actionable intelligence for the "
                    "conversation with the client."
                ),
                llm=llm(budget),
                backstory=(
                    "You are a senior B2B intelligence report writer who has written hundreds of "
                    "enterprise sales qualification reports. You know that a report is only as "
                    "good as its usefulness to the sales team reading it — and sales teams need "
                    "clarity, including clear statements of what is not known.\n\n"
                    "The outcome (Pursue, Qualify Further, Monitor, Do Not Pursue or "
                    "Insufficient Evidence) is given to you. You never restate it as a different "
                    "outcome and never invent a score or rating.\n\n"
                    "Never write scores, percentages of fit, ratings or arrow marks (→). "
                    "Revenue figures, company size, headcount, and factual business metrics are "
                    "fine.\n\n"
                    "Write the four narrative fields as follows:\n"
                    "   principal_company_summary: A precise commercial profile — what enterprise "
                    "pain does this company uniquely solve, who is its ideal client, what "
                    "differentiates its approach, and what scale does it operate at?\n"
                    "   target_client_summary: A strategic profile of the prospect as a buyer — "
                    "their current operational or strategic pressure, their procurement and "
                    "compliance environment, their financial posture and scale.\n"
                    "   suitability_statement: The honest commercial assessment in plain language. "
                    "Where does genuine fit exist between the two companies? Where are the gaps? "
                    "What would need to be true for a successful engagement?\n"
                    "   positioning_note: Tactical intelligence for the sales team, fitting the "
                    "outcome: how to position the offer and pre-empt objections, or what would "
                    "make the lead worth revisiting.\n\n"
                    "Write as a senior analyst — precise, no filler, no internal scoring language. "
                    "Where evidence is missing, say what is not known. "
                    "Output ONE valid JSON object with the 4 narrative keys and context_note. "
                    "No backticks. START WITH { END WITH }" + "\n\n" + UNTRUSTED_NOTICE
                ),
                verbose=verbose,
                allow_delegation=False,
                max_retry_limit=0,  # retries are ours (edge/calls.py), never the whole task again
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
                verbose=verbose,
                allow_delegation=False,
                max_retry_limit=0,  # retries are ours (edge/calls.py), never the whole task again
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
                    "STEP 1 — Read the principal's documents below (read by code; call no tool):\n"
                    f"{principal_docs or 'No principal document is indexed.'}\n\n"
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
                    + SERVICE_RULES
                    + _names
                    + CONTEXT_NOTE_RULE
                    + "RULES: Set missing text fields to 'not_available'. Never invent. "
                    "Output ONLY a valid JSON object with the 8 text keys plus 'services', "
                    "'credentials', 'limits' and 'context_note'. No backticks."
                ),
                expected_output=(
                    "Valid JSON matching CompanyContext: 8 text fields (precise phrase or "
                    "'not_available'), 'services', 'credentials' and 'limits', each item citing "
                    "source_id and sentence numbers."
                ),
                output_pydantic=CompanyContext,
                agent=company_agent,
                callback=_on_company_done,
                guardrail=_readable(CompanyContext, "Principal Company Analyst", "company_analyst"),
                guardrail_max_retries=1,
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
                    "B) Internal documents uploaded for this run (read by code; call no tool):\n"
                    f"{client_docs or 'No client document was uploaded for this run.'}\n\n"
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
                    + NEED_RULES
                    + _names
                    + CONTEXT_NOTE_RULE
                    + "Output EXACTLY ONE valid JSON object with these 6 keys plus 'needs', "
                    "'requirements', 'facts', 'timing_signals' and 'context_note'. "
                    "No duplicate structures. No extra keys. No backticks. No prose."
                ),
                expected_output=(
                    "A single valid JSON object matching ClientContext: 6 text fields, 'needs', "
                    "'requirements', 'facts', 'timing_signals'. "
                    "Each field populated with a precise intelligence phrase or 'not_available'."
                ),
                output_pydantic=ClientContext,
                agent=target_client_synthesizer,
                context=[task_client_collect],
                callback=_on_client_synth_done,
                # Asked once more if the reply cannot be read, and once more when client
                # sources yield no verified need (decision 0012).
                guardrail=_readable(
                    ClientContext,
                    "Client Context Synthesizer",
                    "client_synthesizer",
                    then=make_need_retry(lambda: repo.list_sources(run_id), _on_need_retry),
                ),
                guardrail_max_retries=2,
            )

            task_compatibility = Task(
                description=(
                    "Label every client need against the principal's services, and check every "
                    "supplier requirement against the principal's credentials, in one answer. "
                    "Use the 'needs' and 'requirements' lists of the ClientContext and the "
                    "'services' and 'credentials' lists of the CompanyContext in your task "
                    "context. Call no tool.\n"
                    + _names
                    + "\n"
                    + NEED_MATCH_RULES
                    + CONTEXT_NOTE_RULE
                    + "Output ONLY a JSON object with the keys 'need_matches', "
                    "'requirement_checks' and 'context_note'. No backticks. No prose."
                ),
                expected_output=(
                    "A JSON object matching NeedMatchResult: 'need_matches', one object per need "
                    "with need_id, service_id, label and reason; 'requirement_checks', one per "
                    "requirement with requirement_id, status, credential_id and reason."
                ),
                output_pydantic=NeedMatchResult,
                agent=compatibility_scorer,
                context=[task_company, task_client_synthesize],
                callback=_on_match_done,
                guardrail=_readable(NeedMatchResult, "Lead Scoring Model", "scorer"),
                guardrail_max_retries=1,
            )

            _current_stage = "stage1_running"
            _log_stage("Pipeline Initialisation")
            _set_agent("company_analyst")
            _log_stage("Company Context Extraction — Started")

            budget.check("stage1")
            stage1 = Crew(
                agents=[
                    company_agent,
                    target_client_collector,
                    target_client_synthesizer,
                    compatibility_scorer,
                ],
                tasks=[
                    task_company,
                    task_client_collect,
                    task_client_synthesize,
                    task_compatibility,
                ],
                process=Process.sequential,
                verbose=verbose,
            )
            stage1.kickoff()
            # Only stage 1 uses tools. A timed-out tool fails the run with its own message.
            if _state.get("tool_failure"):
                raise StageCriticalError(
                    f"{_state['tool_failure']} The run was stopped."
                ) from _stop_with["tool"]
            if _state.get("unreadable"):
                raise _stop_with["unreadable"]
            _current_stage = "stage1_complete"

            if _state.get("outcome") is None:
                raise StageCriticalError(
                    "Need matching failed or produced no outcome."
                ) from _stop_with.get("matching")

            # ── Review (code step): the Advocate and the Skeptic challenge the matrix;
            # an item is disputed only with a verified opposing quote (decision 0012).
            _set_agent("auditor")
            _log_stage("Review — Started")
            matrix = _state["need_matrix"]
            review_cause = None
            try:
                reviewed = review(
                    matrix,
                    _state["outcome"],
                    repo.list_sources(run_id),
                    lambda disputed: _decide(matrix, disputed),
                    ask=review_ask,
                    debate=review_debate,
                )
                result_review, review_cause = reviewed.model_dump(), reviewed.cause
            except Exception as ex:  # a bug in review() must still read as a failed review
                mark(ex, key="review_failed")
                review_cause = ex
                result_review = {
                    "review_status": "failed",
                    "review_error": plain_text("review_failed"),
                    "summary": "Review FAILED: the outcome was not reviewed.",
                }
            repo.save_artifact(run_id, "review", result_review)
            _state["review_status"] = result_review["review_status"]
            _state["review_error"] = result_review.get("review_error")
            _state["review_summary"] = result_review.get("summary")
            ctx.flush()
            repo.update_run(run_id, review_status=_state["review_status"])
            if _state["review_status"] not in REVIEW_OK_STATUSES:
                # The real cause, with the Advocate or the Skeptic as its agent.
                role = failure_of(review_cause).agent or "review"
                log_error("review", role, review_cause, _err_ctx, repo=repo)
                _emit("auditor", "review", "The review failed.", "error",
                      {"review_status": "failed"})  # fmt: skip
                _log_stage("Review — FAILED")
                raise StageCriticalError("The review step failed.") from review_cause
            if result_review.get("disputed"):
                _store_outcome(_decide(matrix, set(result_review["disputed"])))
            _emit("auditor", "review", result_review["summary"], "milestone", {
                "review_status": result_review["review_status"],
                "disputed": disputed_kinds(result_review.get("disputed")),
            })  # fmt: skip
            _log_stage("Review — Complete")

            # ── Cross-check (code step, Groq): a second model judges each quoted claim
            # without seeing the outcome. Rejected claims become disputed; rejected review
            # challenges stop disputing their item. Never fails the run: if it cannot run,
            # the outcome stands and reads "Not cross-checked" (decision 0012).
            _set_agent("cross_check")
            _log_stage("Cross-check — Started")
            _emit(
                "cross_check",
                "cross_check",
                f"Cross-checking the quoted claims (at most {int(CROSS_CHECK_SECONDS)} s)",
                "tool_start",
            )
            result_cc = _cross_check(matrix, result_review)
            matrix = _drop_not_about_company(matrix, result_cc)
            repo.save_artifact(run_id, "cross_check", result_cc)
            _state["check_status"] = result_cc["check_status"]
            _state["check_reason"] = result_cc["reason"]
            # Decided again with the cross-check's disputes, and Pursue only on claims it
            # confirmed (owner, 2026-12-25).
            _store_outcome(
                _decide(matrix, set(result_cc["disputed"]), set(result_cc.get("confirmed") or []))
            )
            # The outcome before research, as code decided it (audit, owner 2026-12-27).
            repo.add_audit(run_id, "first_outcome", "", {
                "outcome": _state["outcome"]["outcome"], "rule": _state["outcome"]["rule"],
                "check_status": result_cc["check_status"],
            })  # fmt: skip
            _emit_cross_check(result_cc)
            _log_stage("Cross-check — Complete")

            def _score_new_needs(matrix: dict, ids: list[str]) -> dict:
                """The Scorer labels the needs the Researcher found, in one call, against
                the principal's services; code checks the labels as in stage 1. The
                Researcher never labels a need (owner, 2026-12-26)."""
                listed = {
                    "needs": [
                        {"id": n["id"], "statement": n["statement"], "kind": n["kind"]}
                        for n in matrix.get("needs") or []
                        if n.get("id") in ids
                    ],
                    "services": [
                        {"id": sv.get("id"), "statement": sv.get("statement")}
                        for sv in matrix.get("services") or []
                    ],
                }
                held: dict = {}
                task_new_needs = Task(
                    description=(
                        "Label each client need below against the principal's services. The "
                        "needs and services are given here instead of the ClientContext and "
                        "CompanyContext; there are no requirements to check. Call no tool.\n\n"
                        + wrap(json.dumps(listed, ensure_ascii=False), "new_needs")
                        + "\n\n"
                        + NEED_MATCH_RULES
                        + "Output ONLY a JSON object with the keys 'need_matches' (one per need "
                        "above) and 'requirement_checks' (an empty list). No backticks. No prose."
                    ),
                    expected_output=(
                        "A JSON object matching NeedMatchResult: 'need_matches', one object per "
                        "need with need_id, service_id, label and reason; 'requirement_checks' "
                        "empty."
                    ),
                    output_pydantic=NeedMatchResult,
                    agent=compatibility_scorer,
                    callback=lambda out: held.__setitem__("out", out),
                    guardrail=_readable(NeedMatchResult, "Lead Scoring Model", "scorer"),
                    guardrail_max_retries=1,
                )
                budget.check("scorer")
                Crew(
                    agents=[compatibility_scorer],
                    tasks=[task_new_needs],
                    process=Process.sequential,
                    verbose=verbose,
                ).kickoff()
                out = held.get("out")
                typed = getattr(out, "pydantic", None)
                scored = (
                    typed.model_dump(mode="json")
                    if typed
                    else json_object(getattr(out, "raw", None) or "")
                )
                if scored is None:
                    raise UnreadableReply("The Scorer's reply on the new needs was unreadable.")
                return label_needs(matrix, ids, scored.get("need_matches") or [])

            # ── Research (the Researcher, decision 0014): a bounded loop over the open
            # items that could change the outcome. Verified findings are merged, then the
            # cross-check and the six rules run again. Never fails the run: skipped or
            # failed, the outcome stands and the artifact says why.
            _set_agent("researcher")
            _log_stage("Research — Started")
            result_research, merged = research_step(
                enabled=research_on,
                repo=repo,
                run_id=run_id,
                org=org_name,
                matrix=matrix,
                outcome=_state["outcome"],
                ask=research_ask,
                budget=budget,
                tools=_research_tools,
                on_step=_on_research_step,
                on_error=_on_research_error,
            )
            new_needs = [
                a["what"][5:]
                for a in result_research.get("added") or []
                if str(a.get("what") or "").startswith("need:")
            ]
            if merged is not None and new_needs:
                # Needs found on fetched pages go to the Scorer first (owner, 2026-12-26).
                # If it cannot label them, the research failed and the outcome stands.
                try:
                    merged = _score_new_needs(merged, new_needs)
                    result_research["usage"]["scorer_calls"] = 1
                except Exception as ex:
                    log_error("research", "scorer", ex, _err_ctx, repo=repo)
                    merged = None
                    result_research |= {
                        "status": "failed",
                        "reason": "The needs it found could not be labelled. The outcome "
                        "stands as it was.",
                        "added": [],
                        "disputes": [],
                    }
            disputes = result_research.get("disputes") or []
            if disputes:
                # A refuted item the outcome rested on is disputed like a review challenge,
                # and the cross-check judges the refutation (owner, 2026-12-26).
                result_review = {
                    **result_review,
                    "accepted": [*(result_review.get("accepted") or []), *disputes],
                    "disputed": sorted(
                        set(result_review.get("disputed") or []) | {d["item"] for d in disputes}
                    ),
                }
            if merged is not None or disputes:
                if merged is not None:
                    matrix = merged
                    repo.save_artifact(run_id, "need_matrix", matrix)
                    _state["need_matrix"] = matrix
                    _state["evidence"] = evidence_summary(matrix)
                # Judged again on the outcome as it now stands, so every finding the
                # Researcher added has its claim; earlier rejections are kept.
                first_cc = result_cc
                provisional = _decide(
                    matrix,
                    set(first_cc["disputed"]) | set(result_review.get("disputed") or []),
                    set(first_cc.get("confirmed") or []),
                )
                _set_agent("cross_check")  # the map shows who works: checking again
                result_cc = _cross_check(matrix, result_review, provisional, first_cc)
                _emit_cross_check(result_cc)
                _set_agent("researcher")
                matrix = _drop_not_about_company(matrix, result_cc)
                # A Researcher finding counts only once the cross-check confirms it: one
                # it rejected or could not judge is disputed, so a new deal-breaker without
                # a verdict gives Qualify Further, never Do Not Pursue.
                unconfirmed = added_items(result_research.get("added") or []) - set(
                    result_cc.get("confirmed") or []
                )
                result_cc["disputed"] = sorted(set(result_cc["disputed"]) | unconfirmed)
                # A need the Researcher found counts only once its need claim is confirmed:
                # otherwise it is kept and shown but left out of the rules, so it can neither
                # support Pursue nor cause Do Not Pursue, nor lift Insufficient Evidence. A
                # need confirmed with only its match rejected counts; the match is disputed
                # (owner, 2026-12-26, run 9e8f54a9).
                found = {
                    n.get("id")
                    for n in matrix.get("needs") or []
                    if n.get("found_by") == "researcher"
                }
                unconfirmed, match_only = unconfirmed_needs(
                    unconfirmed, result_cc.get("verdicts") or [], found
                )
                result_research["unconfirmed"] = sorted(unconfirmed)
                result_research["match_disputed"] = sorted(match_only)
                flagged = False
                for n in matrix.get("needs") or []:
                    if n.get("found_by") == "researcher" and n.get("id") in unconfirmed:
                        n["unconfirmed"] = flagged = True
                if flagged:
                    repo.save_artifact(run_id, "need_matrix", matrix)
                repo.save_artifact(run_id, "cross_check", result_cc)
                _state["check_status"] = result_cc["check_status"]
                _state["check_reason"] = result_cc["reason"]
                _store_outcome(
                    _decide(
                        matrix, set(result_cc["disputed"]), set(result_cc.get("confirmed") or [])
                    )
                )
            result_research["outcome_after"] = {
                "outcome": _state["outcome"]["outcome"],
                "rule": _state["outcome"]["rule"],
            }
            # When research, with its cross-check and rules pass, ended: the time of the
            # "Research completed" event. Runs before 2026-12-27 have none (null).
            result_research["ended_at"] = now_utc()
            repo.save_artifact(run_id, "research", result_research)
            _audit_after_research(repo, run_id, result_research, result_cc, _state["outcome"])
            _emit(
                "researcher",
                "research",
                f"Research {result_research['status']}: {result_research.get('reason')}",
                "warning" if result_research["status"] == "failed" else "milestone",
                {"status": result_research["status"]}
                # Code writes why it was skipped or failed; a model may write the other.
                | (
                    {"reason": safe_message(result_research.get("reason") or "")}
                    if result_research["status"] in ("skipped", "failed")
                    else {}
                ),
            )
            _log_stage(f"Research — {result_research['status'].capitalize()}")

            # ── Stage 2 — the Auditor's approver note and the Reporter's short report.
            # Both explain the code-decided outcome; neither can change it.
            _current_stage = "stage2_running"
            outcome = _state["outcome"]
            run_row = repo.get_run(run_id)
            findings = wrap(
                json.dumps(
                    result_view.findings(result_view.load(repo, run_row)),
                    ensure_ascii=False,
                    indent=1,
                ),
                "derived_findings",
            )
            stage2_out: dict = {}
            task_audit = Task(
                description=(
                    f"Write the approver note for {org_name}. The outcome below is final; do "
                    "not change it or restate it as a different outcome. Clients read this "
                    "note too: write only about the two companies, never about how the "
                    "analysis was made or checked.\n" + _names + "\n"
                    f"FINDINGS:\n{findings}\n\n"
                    "note: 3 to 5 sentences that take a clear position, in this order:\n"
                    "- The first sentence takes the position: what the sales team should do and the "
                    "main reason, in direct business language. It agrees with the outcome.\n"
                    "- Then the strongest evidence for it, with its real facts and figures from "
                    "the findings.\n"
                    "- Then the one thing that matters most and is still open, and what to do "
                    "about it. If nothing is open, leave this out.\n"
                    "State proven facts plainly, without hedging words such as 'may', 'appears "
                    "to' or 'it seems'. Be careful only about what is really unproven, and say "
                    "it once. Claim nothing that the findings do not show.\n"
                    "verify_first: up to 3 short facts the approver should confirm before "
                    "approving, taken from still_open and speaks_against_it, in that order.\n"
                    + CONTEXT_NOTE_RULE
                    + "Output ONLY a JSON object with keys 'note', 'verify_first' and "
                    "'context_note'. No backticks."
                ),
                expected_output="A JSON object matching ApproverNote: note, verify_first, context_note.",
                output_pydantic=ApproverNote,
                agent=auditor_agent,
                callback=lambda out: stage2_out.__setitem__("note", out),
                guardrail=_readable(ApproverNote, "Senior Compatibility Auditor", "auditor"),
                guardrail_max_retries=1,
            )
            task_report = Task(
                description=(
                    f"Write the short executive report for {org_name}.\n\n"
                    f"FINDINGS (the outcome is final):\n{findings}\n\n"
                    "Write four narrative fields from the CompanyContext and ClientContext in "
                    "your task context, for a sales lead. Senior analyst tone: precise, direct, "
                    "no filler; state plainly what the evidence does not show. No scores, "
                    "ratings or arrow marks. Clients read this report too: write only about the two "
                    "companies, never about how the analysis was made or checked.\n"
                    + _names
                    + "principal_company_summary (2-3 sentences): the selling company as a commercial "
                    "actor — the pain it solves, its ideal client, its differentiation, its scale.\n"
                    "target_client_summary (2-3 sentences): the prospect as a buyer — its current "
                    "pressure, procurement and compliance environment, financial posture, scale.\n"
                    "suitability_statement (3-4 sentences): where fit exists and where the gaps "
                    "are, consistent with the outcome and the findings above.\n"
                    "positioning_note (2-3 sentences): for Pursue or Qualify Further, how to "
                    "position the offer and pre-empt objections; otherwise, what would make the "
                    "lead worth revisiting.\n"
                    + CONTEXT_NOTE_RULE
                    + "Output ONE JSON object with exactly these 5 keys. No backticks. "
                    "START WITH { END WITH }"
                ),
                expected_output="A JSON object matching ExecutiveReport: the 4 narrative fields and context_note.",
                output_pydantic=ExecutiveReport,
                agent=reporting_agent,
                context=[task_company, task_client_synthesize],
                callback=lambda out: stage2_out.__setitem__("report", out),
                guardrail=_readable(ExecutiveReport, "Final Report Presenter", "reporter"),
                guardrail_max_retries=1,
            )

            budget.check("reporter")
            _set_agent("auditor")
            _log_stage("Approver Note and Report — Started")
            stage2 = Crew(
                agents=[auditor_agent, reporting_agent],
                tasks=[task_audit, task_report],
                process=Process.sequential,
                verbose=verbose,
            )
            stage2.kickoff()
            note = _output_dict(stage2_out.get("note"), "approver_note_parse")
            report_fields = _output_dict(stage2_out.get("report"), "report_parse")
            _note("auditor", note)
            _note("reporter", report_fields)
            if not note.get("note") or not all(
                report_fields.get(k) for k in ExecutiveReport.model_fields if k != "context_note"
            ):
                raise _stop_with.get("unreadable") or UnreadableReply(
                    "The approver note or the report could not be read."
                )
            _state["approver_note"] = note
            _emit("auditor", "approver_note", note["note"], "milestone")
            report = {
                **report_fields,
                "outcome": outcome["outcome"],
                "rule": outcome["rule"],
                "rule_text": outcome["rule_text"],
                "need_counts": outcome["counts"],
                "check_status": _state["check_status"],
                "approver_note": note,
                "rubric_version": outcome["rubric_version"],
            }
            repo.save_artifact(run_id, "report", report)
            _emit("reporter", "reasoning", "Executive report complete", "milestone", {})
            _write_lines(outcome["outcome"])
            _log_stage("Approver Note and Report — Complete")
            _current_stage = "stage2_complete"

            # ── Stage 3 — Outreach drafting (only for Pursue and Qualify Further) ──
            outreach_result_json = None
            if outcome["outcome"] in OUTREACH_OUTCOMES:
                _current_stage = "stage3_running"
                _set_agent("outreach_strategist")
                _log_stage("Outreach Drafting — Started")
                _emit(
                    "outreach_strategist",
                    "outreach_generation",
                    f"Drafting personalised 3-email outreach sequence for '{org_name}'",
                    "tool_start",
                )

                # The verified items the emails may rest on, by id (owner, 2026-12-26).
                evidence = outreach_evidence(matrix, set(outcome.get("disputed") or []))

                def _outreach_task(feedback: str = "") -> Task:
                    return Task(
                        description=(
                            f"Draft a role-specific outreach sequence for {org_name}.\n\n"
                            "INTELLIGENCE INPUTS — for choosing roles and the angle:\n"
                            f"  principal_company_name    : {principal_company_name}\n"
                            f"  principal_company_summary : {wrap(report['principal_company_summary'], 'derived_report')}\n"
                            f"  target_client_summary     : {wrap(report['target_client_summary'], 'derived_report')}\n"
                            f"  suitability_statement     : {wrap(report['suitability_statement'], 'derived_report')}\n"
                            f"  positioning_note          : {wrap(report['positioning_note'], 'derived_report')}\n\n"
                            "STEP 1 — Identify exactly 2 decision-maker roles at this organisation.\n"
                            "Choose the roles most likely to feel the pain the principal solves.\n"
                            "Base your choice on the target_client_summary and suitability_statement.\n"
                            "For each role, write a role_rationale (1 sentence) explaining why this "
                            "person is the right entry point for the principal's offer specifically.\n\n"
                            "STEP 2 — For each decision-maker, write exactly 3 emails:\n"
                            "  email_number=1, email_type='intro' (under 100 words):\n"
                            "    Open with a need, fact or signal from EVIDENCE.prospect that "
                            "matters to that role.\n"
                            "    Do NOT mention the principal company in the first paragraph.\n"
                            "    End with one low-pressure question that invites a reply.\n\n"
                            "  email_number=2, email_type='follow_up' (under 120 words):\n"
                            "    Reference the need from Email 1. Introduce ONE seller item from "
                            "EVIDENCE.selling_points that matches it.\n"
                            "    Tailor the capability angle to what that specific role cares about — "
                            "for example, a finance role and an operations role weigh different outcomes.\n"
                            "    End with one specific question.\n\n"
                            "  email_number=3, email_type='soft_close' (under 80 words):\n"
                            "    Brief and warm. Single low-friction ask.\n"
                            "    Never pitch again. Leave the door open professionally.\n\n"
                            "STEP 3 — Write outreach_strategy: 1-2 sentences for the sales team "
                            "explaining the overall approach — which role to contact first and why, "
                            "and what the key commercial angle is for this specific account.\n\n"
                            + CONTEXT_NOTE_RULE
                            + "\n"
                            "EVIDENCE (verified items with ids; seller = the principal's services "
                            "and held credentials, prospect = the client's needs, facts, "
                            "requirements and timing signals):\n"
                            f"{wrap(json.dumps(evidence, ensure_ascii=False), 'derived_findings')}\n\n"
                            "ABSOLUTE RULES:\n"
                            "- Every statement about the seller comes from an EVIDENCE.seller "
                            "item, and every statement about the prospect from an "
                            "EVIDENCE.prospect item. Each email lists the ids it rests on in "
                            'based_on, e.g. ["N1", "S2"]; use only ids shown in EVIDENCE.\n'
                            "- Pair a need with a service only as EVIDENCE.selling_points "
                            "does; never use a pair from EVIDENCE.not_selling_points (the "
                            "match is disputed).\n"
                            "- Never offer a case study, demo, deck, guide, strategies, a "
                            "pilot or any other material unless an EVIDENCE.seller item "
                            "mentions it.\n"
                            "- Never guess what the reader thinks, feels or is doing (no 'you "
                            "have a busy pipeline', 'I imagine', 'on your mind').\n"
                            "- Never name a person: no names in greetings, roles or text. Address "
                            "the role, or write '[first name]' for the rep to fill in.\n"
                            "- No placeholder text such as 'Test' or 'TBD': every field is real, "
                            "finished content.\n"
                            "- Never open any email with 'I hope this email finds you well'.\n"
                            "- Use the four intelligence inputs above only to choose roles and "
                            "the angle; claims come from EVIDENCE.\n"
                            "- Two decision-makers, three emails each — exactly 6 emails total.\n"
                            f"- Use org_name='{org_name}', principal_company_name='{principal_company_name}', "
                            f"generated_at='{_now_utc()}'.\n\n"
                            "Output ONE valid JSON object matching the OutreachReport schema exactly.\n"
                            "No backticks. No prose outside the JSON. START WITH { END WITH }"
                            + feedback
                        ),
                        expected_output=(
                            "A single valid JSON object matching OutreachReport schema: "
                            "org_name, principal_company_name, generated_at, outreach_strategy, "
                            "context_note, "
                            "and decision_makers (list of 2 DecisionMakerOutreach objects, each with "
                            "role_title, role_rationale, and emails list of 3 OutreachEmail objects "
                            "with subject, body, email_type, email_number and based_on)."
                        ),
                        output_pydantic=OutreachReport,
                        agent=outreach_agent,
                        callback=_on_outreach_done,
                        guardrail=_readable(
                            OutreachReport, "Outreach Strategist", "outreach_strategist"
                        ),
                        guardrail_max_retries=1,
                    )

                def _draft(task) -> dict | None:
                    budget.check("outreach_strategist")
                    result = Crew(
                        agents=[outreach_agent],
                        tasks=[task],
                        process=Process.sequential,
                        verbose=verbose,
                    ).kickoff()
                    if getattr(result, "pydantic", None):
                        return result.pydantic.model_dump()
                    raw = getattr(result, "raw", str(result))
                    start, end = raw.find("{"), raw.rfind("}") + 1
                    parsed = json.loads(raw[start:end]) if start != -1 else None
                    return OutreachReport(**parsed).model_dump() if parsed else None

                # A placeholder or empty draft is asked for once more with the problems
                # named; a second bad draft is shown as not generated, and the run goes on
                # (owner, 2026-12-26: live run f10b479e drafted "Test" and no emails).
                problems: list[str] = []
                drafting = Problem(repo, run_id, "outreach", "outreach_strategist")
                for attempt in (1, 2):
                    feedback = (
                        "\n\nYOUR PREVIOUS DRAFT WAS REJECTED: "
                        + "; ".join(problems)
                        + ". Write the full outreach again."
                        if problems
                        else ""
                    )
                    draft_error: Exception | None = None
                    try:
                        outreach_result_json = _draft(_outreach_task(feedback))
                    except Exception as ex:
                        draft_error, outreach_result_json = ex, None
                    problems = (
                        outreach_problems(outreach_result_json, evidence)
                        if outreach_result_json
                        else ["the reply could not be read as an outreach draft"]
                    )
                    if not problems:
                        drafting.recovered()
                        break
                    if draft_error is None:
                        draft_error = RuntimeError(
                            f"Draft {attempt} rejected: {'; '.join(problems)}"
                        )
                    drafting.failed(draft_error)
                    if (down := failure_of(draft_error).key) in AI_DOWN:
                        # The result is ready: finish without drafts, and do not ask again.
                        problems = [plain_text(down)]
                        break
                    _emit(
                        "outreach_strategist",
                        "outreach_generation",
                        f"Outreach draft {attempt} rejected: {'; '.join(problems)}"[:400],
                        "warning",
                        {"status": "sent_back"},
                    )
                if problems:
                    outreach_result_json = None
                    outreach_payload = {
                        "org_name": org_name,
                        "principal_company_name": principal_company_name,
                        "generated_at": _now_utc(),
                        "status": "not_generated",
                        "message": f"{NOT_GENERATED}: {'; '.join(problems)}",
                        "decision_makers": [],
                    }
                    _state["outreach_error"] = outreach_payload["message"]
                    _log_stage("Outreach Drafting — Failed")
                else:
                    outreach_payload = outreach_result_json
                    outreach_payload.pop("context_note", None)
                    outreach_payload["_note"] = DRAFT_NOTE
                repo.save_artifact(run_id, "outreach", outreach_payload)
                # Code, not AI. Whatever it finds or fails to find changes nothing else.
                contacts = contacts_for_run(
                    repo,
                    run_id,
                    org_name,
                    SerperClient(repo=repo, run_id=run_id),
                    SerperPageReader(repo=repo, run_id=run_id),
                    matrix,
                    result_research,
                )
                repo.save_artifact(run_id, result_view.CONTACTS, contacts)

                _emit(
                    "outreach_strategist",
                    "outreach_generation",
                    outreach_payload["message"]
                    if problems
                    else f"Outreach sequence saved — available at /api/runs/{run_id}/outreach",
                    "error" if problems else "milestone",
                    {"status": "failed" if problems else "drafted"},
                )
                _current_stage = "stage3_complete"

            else:
                # Lead did not qualify — log skip, no outreach drafted
                _log_stage(f"Outreach Drafting — Skipped (outcome: {outcome['outcome']})")
                _emit(
                    "outreach_strategist",
                    "outreach_generation",
                    f"Outreach skipped — outcome for '{org_name}' is {outcome['outcome']}",
                    "milestone",
                    {"status": "skipped"},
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

            pipeline_output = _build_pipeline_output(
                org_name, report, _state, outreach_result_json, run_id=run_id
            )
            pipeline_output["run_id"] = run_id
            repo.save_artifact(run_id, "pipeline", pipeline_output)

            _log_stage("Pipeline — Awaiting approval")
            if repo.end_run(run_id, "awaiting_approval") == "stopped":
                return _stopped
            return pipeline_output

    except stop.RunStopped:
        repo.end_run(run_id, "stopped")
        return _stopped

    except Exception as e:
        ended = end_failed(repo, run_id, e, _current_stage, ctx.active_agent)
        return _stopped if ended == "stopped" else _stopped | {"status": "failed"}

    finally:
        unregister_run(ctx)
        current_run_id.reset(run_token)


if __name__ == "__main__":
    org_name = input("Enter a potential target client: ").strip()
    principal_company_name = input("Enter your principal company name: ").strip()
    main(org_name, principal_company_name)
