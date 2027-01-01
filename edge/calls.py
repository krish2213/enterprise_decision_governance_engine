"""Calling the AI service: up to five tries, one usage row per try, and one error row per
problem, however many tries it took."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone

from edge.failures import AiProblem, EmptyReply, agent_of, ai_message, ai_problem, mark

logger = logging.getLogger("edge")

WAITS = (5, 10, 20, 40)  # seconds after tries 1 to 4; 75 s in all outlasts a minute's limit
MAX_WAIT = 60
AI_STAGE = "ai_call"


class Problem:
    """One row in run_errors for one problem: opened by the first failure, counted up by
    the next ones, and marked recovered only when that same call later worked."""

    def __init__(self, repo, run_id: str | None, stage: str, agent: str):
        self.repo, self.run_id, self.stage, self.agent = repo, run_id, stage, agent
        self.id: int | None = None
        self.tries, self.waits = 0, []

    def failed(self, exc: BaseException, wait: float | None = None, message: str | None = None):
        """Record a failed try; the exception then carries this row's id."""
        self.tries += 1
        if wait is not None:
            self.waits.append(wait)
        if self.repo is None:
            return None
        if self.id is None:
            from error_handler import log_error

            self.id = log_error(
                self.stage,
                self.agent,
                exc,
                {"run_id": self.run_id, "tries": self.tries, "waits": self.waits},
                repo=self.repo,
                message=message,
            ).get("error_id")
        else:
            self._safely(lambda: self.repo.note_tries(self.id, self.tries, self.waits))
        mark(exc, error_id=self.id)
        return self.id

    def recovered(self) -> None:
        if self.id is not None:
            self._safely(lambda: self.repo.resolve_error(self.id))

    def _safely(self, write: Callable[[], None]) -> None:
        try:
            write()
        except Exception:  # the log row is kept as it was; the call itself goes on
            logger.exception("error record %s not updated", self.id)


def elapsed_ms(since: float) -> int:
    return max(0, round((time.perf_counter() - since) * 1000))


def run_tries(
    fn: Callable,
    *,
    repo,
    run_id: str | None,
    provider: str,
    node: str,
    kind: str,
    model: str,
    sleep: Callable[[float], None],
    before: Callable[[], None] | None = None,
    reset_at: Callable[[], datetime] | None = None,
    waits: tuple = WAITS,
):
    """fn() with retries while the service is busy. A daily limit and any other error are
    never retried. The exception raised at the end carries the reason key, the agent, the
    error row and, for a daily limit, when the quota resets."""
    agent = agent_of(node)
    problem = Problem(repo, run_id, AI_STAGE, agent or node)

    def record(**fields) -> None:
        if repo is not None:
            repo.record_usage(
                run_id, provider, node, kind, 1, False, model=model, attempt=attempt, **fields
            )

    def step(text: str, step_kind: str) -> None:
        if repo is not None and run_id:
            repo.live(run_id).add_step(run_id, agent or node, "ai_service", text, step_kind)

    attempt = 0
    while True:
        attempt += 1
        if before:
            before()
        started, t0 = datetime.now(timezone.utc), time.perf_counter()
        try:
            result = fn()
            if result is None or (isinstance(result, str) and not result.strip()):
                raise EmptyReply("The AI service sent an empty reply.")
        except Exception as e:
            took, p = elapsed_ms(t0), ai_problem(e)
            final = p.kind != "busy" or attempt > len(waits)
            wait = None if final else min(MAX_WAIT, p.retry_after or waits[attempt - 1])
            error_id = problem.failed(e, wait, ai_message(e, p))
            record(
                started_at=started,
                duration_ms=took,
                status="failed",
                http_status=p.http_status,
                wait_seconds=wait,
                error_id=error_id,
                detail=_detail(e, p),
            )
            if final:
                key = {"daily": "ai_daily_limit", "busy": "ai_busy"}.get(p.kind)
                reset = reset_at() if p.kind == "daily" and reset_at else None
                mark(e, key=key, agent=agent, available_at=reset)
                raise
            step(f"The AI service is busy. Trying again in {wait:g} s", "ai_wait")
            sleep(wait)
            continue
        record(started_at=started, duration_ms=elapsed_ms(t0), status="ok")
        if attempt > 1:
            problem.recovered()
            step("The AI service is answering again.", "ai_ok")
        return result


def _detail(e: BaseException, p: AiProblem) -> dict:
    return {"error": type(e).__name__, "limit": p.kind, "quota": p.quota}
