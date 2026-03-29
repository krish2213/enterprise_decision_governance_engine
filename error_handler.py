import os
import json
import traceback
from datetime import datetime, timezone

# Always write error_log.json to the same directory as this file (BASE_DIR),
# so api.py's download endpoint (which resolves paths from BASE_DIR) can find it.
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ERROR_LOG = os.path.join(_BASE_DIR, "error_log.json")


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
    """
    Appends a structured error entry to error_log.json.
    error_status starts as 'process_terminated'.
    It is updated to 'error_recovered_successfully' if the pipeline
    later completes successfully via resolve_errors().
    """
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "stage": stage,
        "agent": agent,
        "error_type": type(error).__name__,
        "error_message": str(error),
        "is_rate_limit": is_rate_limit_error(error),
        "traceback": traceback.format_exc(),
        "context": context or {},
        # ── Transparency fields ───────────────────────────────────────────────
        "error_status": "process_terminated",
        "resolved": False,
    }
    try:
        try:
            with open(ERROR_LOG, "r", encoding="utf-8") as f:
                logs = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            logs = []
        logs.append(entry)
        with open(ERROR_LOG, "w", encoding="utf-8") as f:
            json.dump(logs, f, indent=2)
    except Exception:
        pass
    return entry


# ── Error resolution — called on successful pipeline completion ───────────────

def resolve_errors(org_name: str) -> int:
    """
    Called at the end of a SUCCESSFUL pipeline run.
    Marks all prior errors for this org as recovered.
    Returns count of resolved entries.

    This preserves full audit transparency — errors are never deleted,
    but their status is updated so the UI can show:
    "Error recovered — pipeline completed successfully"
    instead of showing stale failures from a prior run.
    """
    resolved_count = 0
    try:
        if not __import__("os").path.exists(ERROR_LOG):
            return 0
        with open(ERROR_LOG, "r", encoding="utf-8") as f:
            logs = json.load(f)

        for entry in logs:
            if (
                entry.get("context", {}).get("org_name") == org_name
                and not entry.get("resolved", False)
            ):
                entry["error_status"] = "error_recovered_successfully"
                entry["resolved"] = True
                entry["resolved_at"] = datetime.now(timezone.utc).isoformat()
                resolved_count += 1

        with open(ERROR_LOG, "w", encoding="utf-8") as f:
            json.dump(logs, f, indent=2)

    except Exception:
        pass

    return resolved_count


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
        "error_message": str(error),
        "org_name": org_name,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "partial_data": {
            "initial_score": cache.get("initial_score", None),
            "reviewed_score": cache.get("reviewed_score", None),
            "reviewed_classification": cache.get("reviewed_classification", None),
            "reviewed_dimensions": cache.get("reviewed_dimensions", []),
        },
        "message": (
            f"Pipeline terminated at '{stage}' due to API rate limit. "
            "Partial results have been saved. "
            "Wait and retry, or reduce the number of concurrent requests."
            if is_rate_limit_error(error)
            else
            f"Pipeline terminated at '{stage}' due to an unexpected error. "
            "Check error_log.json for details."
        )
    }


def print_termination_message(partial_report: dict):
    pass