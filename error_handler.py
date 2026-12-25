"""Pipeline errors: structured log line + a row in the run's error table.

Replaces the v1 `error_log.json`, which was rewritten without a lock and whose
write failures were silently ignored.
"""

import contextvars
import logging
import os
import sys
import traceback
from datetime import datetime, timezone

from edge.errors import public_message

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
logger = logging.getLogger("edge")

# Run id for errors raised while a run executes in this context. The MCP tool
# subprocess gets it from the EDGE_RUN_ID environment variable instead.
current_run_id: contextvars.ContextVar = contextvars.ContextVar("edge_run_id", default=None)


def _repository():
    from edge.repository import get_repository

    return get_repository()


def _resolve_run_id(context: dict) -> str | None:
    return context.get("run_id") or current_run_id.get() or os.getenv("EDGE_RUN_ID") or None


# ── Custom exceptions ─────────────────────────────────────────────────────────


class PipelineError(Exception):
    """Base class for all pipeline errors."""

    pass


class RateLimitError(PipelineError):
    """Raised when any API hits rate/token limits."""

    pass


class ToolFailureError(PipelineError):
    """Raised when an MCP tool fails."""

    pass


class StageCriticalError(PipelineError):
    """Raised when a stage fails critically and cannot recover."""

    pass


# ── Rate limit signal detection ───────────────────────────────────────────────

RATE_LIMIT_SIGNALS = [
    "rate limit",
    "quota exceeded",
    "429",
    "too many requests",
    "resource exhausted",
    "token limit",
    "tokens per",
    "requests per",
    "limit exceeded",
    "model overloaded",
    "insufficient_quota",
    "billing",
    "out of tokens",
]


def is_rate_limit_error(error: Exception) -> bool:
    msg = str(error).lower()
    return any(signal in msg for signal in RATE_LIMIT_SIGNALS)


# ── Unified logger ────────────────────────────────────────────────────────────


def log_error(stage: str, agent: str, error: Exception, context: dict = None) -> dict:
    """Record an error: one structured log line, plus a row in `run_errors`.
    If the row cannot be written, that failure is logged too (never swallowed)."""
    context = dict(context or {})
    run_id = _resolve_run_id(context)
    tb = traceback.format_exc() if sys.exc_info()[0] is not None else ""
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "stage": stage,
        "agent": agent,
        "error_type": type(error).__name__,
        "error_message": public_message(error),
        "is_rate_limit": is_rate_limit_error(error),
        "traceback": tb,
        "context": context,
        "error_status": "process_terminated",
        "resolved": False,
    }
    logger.error(
        "pipeline error stage=%s agent=%s type=%s: %s",
        stage,
        agent,
        entry["error_type"],
        str(error),
        exc_info=bool(tb),
        extra={"run_id": run_id, "event": "pipeline_error"},
    )
    try:
        _repository().add_error(run_id, entry)
    except Exception:
        logger.exception(
            "could not persist error record (stage=%s agent=%s)",
            stage,
            agent,
            extra={"run_id": run_id, "event": "error_persist_failed"},
        )
    return entry


# Evidence collection is not retried: if one of these failed, the run finished without
# that evidence, so the error stays open and visible (hard rule 9).
UNRECOVERED_STAGES = ("search", "news", "rag")


def resolve_errors(run_id: str) -> int:
    """Mark a run's earlier errors as recovered once the run completes, except
    evidence-collection errors. Errors are never deleted, only marked."""
    return _repository().resolve_errors(run_id, keep_stages=UNRECOVERED_STAGES)


# ── Partial report builder ────────────────────────────────────────────────────


def build_partial_report(org_name: str, cache: dict, error: Exception, stage: str) -> dict:
    """
    Builds whatever report is possible from cached data
    when the pipeline terminates early.
    """
    return {
        "status": "partial",
        "terminated_at_stage": stage,
        "termination_reason": "rate_limit" if is_rate_limit_error(error) else "pipeline_error",
        "error_message": public_message(error),
        "org_name": org_name,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "partial_data": {
            # What was decided before the run stopped (decision 0012); None if nothing was.
            "outcome": (cache.get("outcome") or {}).get("outcome"),
            "rule": (cache.get("outcome") or {}).get("rule"),
            "need_counts": (cache.get("outcome") or {}).get("counts"),
        },
        "message": (
            f"Pipeline terminated at '{stage}' due to API rate limit. "
            "Partial results have been saved. "
            "Wait and retry, or reduce the number of concurrent requests."
            if is_rate_limit_error(error)
            else f"Pipeline terminated at '{stage}' due to an unexpected error. "
            "See the run's error list for details."
        ),
    }
