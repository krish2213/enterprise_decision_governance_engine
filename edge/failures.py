"""Why an analysis failed: one table of reason keys and sentences, and the code that finds
the real cause behind an exception.

A failure is attached to the exception where it happens (`mark`) and read back wherever
the exception is caught (`failure_of`), so a wrapper such as "review step failed" never
hides a daily limit underneath it. Only status codes, quota names and exception types are
read, never words in an error text."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime

# The page fills in {time} from `available_at`, in the viewer's time zone.
FAIL_TEXT = {
    "ai_busy": "The AI service is busy. Please try again in a few minutes.",
    "ai_daily_limit": "Today's AI limit is reached. You can start again after {time}.",
    "ai_unreadable": "The AI service sent an incomplete answer. Please start again.",
    "step_timeout": "A step took too long to finish. Please start again.",
    "review_failed": (
        "The result couldn't be fully reviewed, so it isn't shown. Please start again."
    ),
    "file_unreadable": (
        "One of your documents couldn't be read. Check your files, then start again."
    ),
    "restarted": "edge restarted while this analysis was running. Please start again.",
    "unknown": "Something went wrong on our side. The details are in the audit log.",
}


def plain_text(key: str | None) -> str:
    """A reason's sentence where no reset time can be filled in."""
    return FAIL_TEXT.get(key, FAIL_TEXT["unknown"]).replace(
        " You can start again after {time}.", ""
    )


AI_DOWN = ("ai_busy", "ai_daily_limit")  # the AI cannot answer: asking again is useless

AGENT_IDS = frozenset(
    (
        "company_analyst",
        "client_collector",
        "client_synthesizer",
        "scorer",
        "advocate",
        "skeptic",
        "researcher",
        "auditor",
        "reporter",
        "outreach_strategist",
    )
)


def agent_of(node: str | None) -> str | None:
    """The agent behind a node name; None for a step that is not an agent's."""
    node = "researcher" if node == "researcher_check" else node
    return node if node in AGENT_IDS else None


@dataclass(frozen=True)
class Failure:
    key: str | None = None
    agent: str | None = None
    error_id: int | None = None
    available_at: datetime | None = None


class FileUnreadable(RuntimeError):
    """An uploaded file could not be found or parsed."""

    fail_key = "file_unreadable"


class EmptyReply(RuntimeError):
    """The AI service answered with nothing."""


def _chain(exc: BaseException | None):
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)


def mark(exc: BaseException, **fields) -> None:
    """Attach what is known about a failure to its exception; what is already there stays."""
    known = getattr(exc, "edge_failure", None) or Failure()
    new = {k: v for k, v in fields.items() if v is not None and getattr(known, k) is None}
    exc.edge_failure = replace(known, **new)


def failure_of(exc: BaseException | None) -> Failure:
    """The failure behind an exception: each field from the first exception in its chain
    that has one. Key None means the cause is not in the table."""
    out = Failure()
    for e in _chain(exc):
        f = getattr(e, "edge_failure", None) or Failure()
        key = f.key or getattr(type(e), "fail_key", None)
        out = Failure(
            out.key or key,
            out.agent or f.agent,
            out.error_id or f.error_id,
            out.available_at or f.available_at,
        )
    return out


# ── Google's errors ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class AiProblem:
    kind: str | None  # "daily" | "busy" | None (asking again would not help)
    http_status: int | None = None
    quota: str | None = None
    retry_after: int | None = None  # whole seconds, as Google gave them


BUSY_STATUSES = (500, 502, 503, 504)
# No answer arrived: a timeout or a dropped connection. httpx's and requests' base classes,
# by name, so neither library is imported here.
_NO_ANSWER = {"TransportError", "ConnectionError", "TimeoutException", "Timeout"}
# httpx counts these as transport errors too, but the request itself is wrong (an illegal
# character in the key, a bad address): asking again would not help.
_BAD_REQUEST = {"LocalProtocolError", "UnsupportedProtocol"}


def _error_details(details) -> list[dict]:
    if isinstance(details, list) and len(details) == 1:
        details = details[0]
    if not isinstance(details, dict):
        return []
    body = details.get("error") if isinstance(details.get("error"), dict) else details
    return [d for d in body.get("details") or [] if isinstance(d, dict)]


def _seconds(delay) -> int | None:
    """Google's retryDelay ("36s", "3.5s") as whole seconds, rounded up; None if absent."""
    try:
        value = math.ceil(float(str(delay).removesuffix("s")))
    except (ValueError, OverflowError):
        return None
    return value if value > 0 else None


def ai_problem(exc: BaseException) -> AiProblem:
    """What kind of AI failure this is, from the HTTP status, the quota id and the retry
    time in Google's error (google.genai APIError, or edge.embeddings.GeminiHttpError)."""
    for e in _chain(exc):
        names = {c.__name__ for c in type(e).__mro__}
        if isinstance(e, EmptyReply | TimeoutError) or (
            names & _NO_ANSWER and not names & _BAD_REQUEST
        ):
            return AiProblem("busy")
        code = getattr(e, "code", None)
        if not isinstance(code, int):
            continue
        quotas, retry = [], None
        for d in _error_details(getattr(e, "details", None)):
            kind = str(d.get("@type") or "")
            if kind.endswith("QuotaFailure"):
                quotas += [
                    str(v.get("quotaId") or "")
                    for v in d.get("violations") or []
                    if isinstance(v, dict)
                ]
            elif kind.endswith("RetryInfo"):
                retry = _seconds(d.get("retryDelay"))
        quotas = [q[:120] for q in quotas if q]
        daily = next((q for q in quotas if "PerDay" in q), None)
        if code == 429:
            return AiProblem(
                "daily" if daily else "busy", code, daily or (quotas[0] if quotas else None), retry
            )
        return AiProblem("busy" if code in BUSY_STATUSES else None, code, None, retry)
    return AiProblem(None)


def ai_message(exc: BaseException, problem: AiProblem) -> str:
    """The technical text for the error log, built from codes only: Google's own message
    may repeat part of the request."""
    parts = [type(exc).__name__]
    if problem.http_status:
        parts.append(f"HTTP {problem.http_status}")
    if problem.quota:
        parts.append(f"quota {problem.quota}")
    return ", ".join(parts)
