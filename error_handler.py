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
from edge.failures import FAIL_TEXT, ai_problem, failure_of, mark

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


class StageCriticalError(PipelineError):
    """Raised when a stage fails critically and cannot recover."""

    pass


# ── Rate limit detection ──────────────────────────────────────────────────────


def is_rate_limit_error(error: BaseException) -> bool:
    """Whether a limit was the cause: HTTP 429 or a daily limit, never words in the text."""
    return ai_problem(error).http_status == 429 or failure_of(error).key == "ai_daily_limit"


# ── Unified logger ────────────────────────────────────────────────────────────


def log_error(
    stage: str,
    agent: str,
    error: BaseException,
    context: dict = None,
    repo=None,
    message: str | None = None,
) -> dict:
    """Record an error: one structured log line, plus a row in `run_errors`; the entry's
    `error_id` is that row. An error whose row was already written (a wrapper around it, or
    the same one caught again) keeps that row: one row per problem. If the row cannot be
    written, that failure is logged too (never swallowed) and `error_id` is None.
    `message` replaces the exception's own text in the row."""
    context = dict(context or {})
    run_id = _resolve_run_id(context)
    tb = traceback.format_exc() if sys.exc_info()[0] is not None else ""
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "stage": stage,
        "agent": agent,
        "error_type": type(error).__name__,
        "error_message": public_message(message or error),
        "is_rate_limit": is_rate_limit_error(error),
        "traceback": tb,
        "context": context,
        "error_status": "process_terminated",
        "resolved": False,
        "error_id": failure_of(error).error_id,
    }
    logger.error(
        "pipeline error stage=%s agent=%s type=%s: %s",
        stage,
        agent,
        entry["error_type"],
        message or str(error),
        exc_info=bool(tb),
        extra={"run_id": run_id, "event": "pipeline_error"},
    )
    if entry["error_id"] is not None:
        return entry
    try:
        entry["error_id"] = (repo or _repository()).add_error(run_id, entry)
        mark(error, error_id=entry["error_id"])
    except Exception:
        logger.exception(
            "could not persist error record (stage=%s agent=%s)",
            stage,
            agent,
            extra={"run_id": run_id, "event": "error_persist_failed"},
        )
    return entry


# ── Partial report builder ────────────────────────────────────────────────────


def build_partial_report(org_name: str, cache: dict, error: BaseException, stage: str) -> dict:
    """What was decided before the run failed, with the plain reason. The technical text
    is in `run_errors` only."""
    key = failure_of(error).key or "unknown"
    return {
        "status": "partial",
        "terminated_at_stage": stage,
        "termination_reason": key,
        "error_message": FAIL_TEXT[key],
        "org_name": org_name,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "partial_data": {
            # What was decided before the run stopped (decision 0012); None if nothing was.
            "outcome": (cache.get("outcome") or {}).get("outcome"),
            "rule": (cache.get("outcome") or {}).get("rule"),
            "need_counts": (cache.get("outcome") or {}).get("counts"),
        },
        "message": FAIL_TEXT[key],
    }
