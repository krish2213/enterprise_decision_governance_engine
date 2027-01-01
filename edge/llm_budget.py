"""LLM quota guard: per-node and per-run call counts, a response cache keyed by a hash
of model, prompt and input, retries with backoff, and a daily budget guard that stops
a run cleanly before the free-tier quota runs out.

The quota day starts at midnight America/Los_Angeles (Google resets Gemini daily
quotas at midnight Pacific time), including across daylight-saving changes.
"""

from __future__ import annotations

import collections
import functools
import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from edge import stop
from edge.calls import AI_STAGE, WAITS, Problem, run_tries
from edge.failures import Failure, agent_of, failure_of, mark

PROVIDER = "gemini"
EMBED_PROVIDER = "gemini_embed"
QUOTA_TZ = ZoneInfo("America/Los_Angeles")  # needs tzdata on Windows (in requirements.txt)


class BudgetExceeded(RuntimeError):
    """The daily LLM budget is (nearly) spent; the run stops cleanly."""

    fail_key = "ai_daily_limit"


class RunAborted(RuntimeError):
    """A step timed out, so the run makes no further LLM calls."""

    fail_key = "step_timeout"


@dataclass
class BudgetConfig:
    daily_limit: int = 20
    safety_margin: int = 2
    # About 13 for a full run (11 measured in four live runs, 2026-12-25, plus outreach
    # and a Synthesizer retry) plus a margin of 3.
    min_calls_per_run: int = 16
    # Seconds to wait after each busy try; Google's own retry time comes first when given.
    waits: tuple = WAITS
    # Requests per minute for the model (15 for gemini-3.5-flash-lite on this project,
    # AI Studio, 2026-12-21). 0 turns the limiter off.
    rpm_limit: int = 15


def config_from_env() -> BudgetConfig:
    return BudgetConfig(
        daily_limit=int(os.getenv("EDGE_LLM_DAILY_LIMIT", "20")),
        safety_margin=int(os.getenv("EDGE_LLM_SAFETY_MARGIN", "2")),
        min_calls_per_run=int(os.getenv("EDGE_LLM_MIN_CALLS_PER_RUN", "16")),
        rpm_limit=int(os.getenv("EDGE_LLM_RPM_LIMIT", "15")),
    )


def quota_day_start(now: datetime) -> datetime:
    """Start of the current quota day (midnight Pacific), returned in UTC because
    usage timestamps are stored in UTC. Midnight is never ambiguous or skipped in
    this zone (US clocks change at 02:00), so the result is always well defined."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local = now.astimezone(QUOTA_TZ)
    start = datetime(local.year, local.month, local.day, tzinfo=QUOTA_TZ)
    return start.astimezone(timezone.utc)


def quota_window(now: datetime) -> tuple[datetime, datetime]:
    """(start, next reset) of the current quota day, both in UTC. The next reset is
    the next Pacific midnight on the wall clock, so a 23- or 25-hour day around a
    daylight-saving change is handled."""
    start = quota_day_start(now)
    local_start = start.astimezone(QUOTA_TZ)
    following = local_start.date() + timedelta(days=1)
    reset = datetime(following.year, following.month, following.day, tzinfo=QUOTA_TZ)
    return start, reset.astimezone(timezone.utc)


def llm_cache_key(model: str, prompt: str, input_text: str) -> str:
    raw = json.dumps([PROVIDER, model, prompt, input_text], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# One per-minute window for every Gemini call in this process, whichever run or step
# makes it (the CrewAI agents, the review, the Researcher): the limit is per project and
# model, not per run (independent review, 2026-12-26).
_RECENT: collections.deque[float] = collections.deque()
_RATE_LOCK = threading.Lock()


def reset_rate_limiter() -> None:
    """Empty the shared window (tests)."""
    with _RATE_LOCK:
        _RECENT.clear()


class LlmBudget:
    def __init__(
        self,
        repo,
        run_id: str | None,
        config: BudgetConfig | None = None,
        sleep=None,
        clock=None,
        monotonic=time.monotonic,
    ):
        self.repo, self.run_id = repo, run_id
        self.config = config or config_from_env()
        # A wait ends at once when the run is asked to stop.
        self._sleep = sleep or (lambda seconds: stop.wait(repo, run_id, seconds))
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._monotonic = monotonic
        self.abort_reason: str | None = None
        self._abort_error: int | None = None
        self._limit: Failure | None = None  # the daily limit this run ran into

    def abort(self, reason: str, error_id: int | None = None) -> None:
        """Refuse every further LLM call for this run. `error_id`: the cause's error row."""
        self.abort_reason, self._abort_error = reason, error_id

    def _check_aborted(self) -> None:
        if self.abort_reason:
            exc = RunAborted(self.abort_reason)
            mark(exc, error_id=self._abort_error)
            raise exc

    # ── quota ───────────────────────────────────────────────────────────────
    def window(self) -> tuple[datetime, datetime]:
        """(start, next reset) of the current quota day, in UTC."""
        return quota_window(self._clock())

    def _day_start(self) -> datetime:
        return quota_day_start(self._clock())

    def used_today(self) -> int:
        return self.repo.usage_units_since(PROVIDER, self._day_start())

    def remaining(self) -> int:
        return max(0, self.config.daily_limit - self.used_today())

    def check(self, node: str) -> None:
        self._check_aborted()
        if self._limit is not None:
            exc = BudgetExceeded("Google's daily limit was reached earlier in this run.")
            mark(exc, **vars(self._limit))
            raise exc
        if self.remaining() <= self.config.safety_margin:
            exc = BudgetExceeded(
                f"Daily LLM budget nearly spent ({self.used_today()} of "
                f"{self.config.daily_limit} calls used today); stopped before node '{node}'."
            )
            agent = agent_of(node)
            mark(exc, agent=agent, available_at=self.window()[1])
            Problem(self.repo, self.run_id, AI_STAGE, agent or node).failed(exc)
            self._limit = failure_of(exc)
            raise exc

    def google_limit_hit(self) -> bool:
        """Whether Google refused a call for its daily quota today, whatever our count is."""
        return self.repo.daily_limit_hit((PROVIDER, EMBED_PROVIDER), self._day_start())

    def can_start_run(self) -> bool:
        return self.remaining() - self.config.safety_margin >= self.config.min_calls_per_run

    def limit_too_low(self) -> bool:
        """True when even a fresh day cannot fit one run: a configuration problem."""
        c = self.config
        return c.daily_limit - c.safety_margin < c.min_calls_per_run

    def start_refusal(self) -> str | None:
        """Why a new run may not start now, or None if it may."""
        c = self.config
        if self.limit_too_low():
            return (
                f"LLM budget misconfigured: EDGE_LLM_DAILY_LIMIT ({c.daily_limit}) is below "
                f"what one run needs ({c.min_calls_per_run} calls plus a margin of "
                f"{c.safety_margin}). Set it from the AI Studio rate-limit page; "
                "see docs/configuration.md."
            )
        if self.google_limit_hit():
            return "Google's daily limit was reached today. Try again after it resets."
        if not self.can_start_run():
            return (
                f"Daily LLM budget nearly spent ({self.used_today()} of {c.daily_limit} "
                "calls used today). Try again tomorrow."
            )
        return None

    # ── rate ────────────────────────────────────────────────────────────────
    def _throttle(self) -> None:
        """Wait so that at most rpm_limit requests start in any 60 seconds."""
        limit = self.config.rpm_limit
        if limit <= 0:
            return
        with _RATE_LOCK:
            now = self._monotonic()
            while _RECENT and now - _RECENT[0] >= 60:
                _RECENT.popleft()
            if len(_RECENT) >= limit:
                wait = 60 - (now - _RECENT[0])
                self._sleep(wait)
                now += wait
                while _RECENT and now - _RECENT[0] >= 60:
                    _RECENT.popleft()
            _RECENT.append(now)

    # ── calls ───────────────────────────────────────────────────────────────
    def call(
        self, node: str, model: str, prompt: str, input_text: str, fn, cacheable=True, valid=None
    ):
        """`valid(reply) -> bool`: a reply that fails it (malformed JSON, say) is returned but
        never cached, and a cached reply that fails it is ignored (independent review,
        2026-12-26)."""
        stop.check(self.repo, self.run_id)
        self._check_aborted()
        key = llm_cache_key(model, prompt, input_text)
        if cacheable:
            hit = self.repo.cache_get(key)
            if hit is not None and _passes(valid, hit):
                self.repo.record_usage(
                    self.run_id, PROVIDER, node, "llm", 0, True, model=model, status="cached"
                )
                return hit

        def before() -> None:
            stop.check(self.repo, self.run_id)
            self.check(node)
            self._throttle()

        try:
            result = run_tries(
                fn,
                repo=self.repo,
                run_id=self.run_id,
                provider=PROVIDER,
                node=node,
                kind="llm",
                model=model,
                sleep=self._sleep,
                before=before,
                reset_at=lambda: self.window()[1],
                waits=self.config.waits,
            )
        except Exception as e:
            failure = failure_of(e)
            if failure.key == "ai_daily_limit":
                self._limit = failure
            raise
        if cacheable and isinstance(result, str) and _passes(valid, result):
            self.repo.cache_put(key, PROVIDER, {"model": model, "node": node}, result)
        return result


def _passes(valid, reply) -> bool:
    if valid is None:
        return True
    try:
        return bool(valid(reply))
    except Exception:
        return False


def json_object(text) -> dict | None:
    """The JSON object in a reply (first "{" to last "}"), or None."""
    text = str(text or "")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def is_json_object(text) -> bool:
    return json_object(text) is not None


def _fits(response_model):
    """A check that a reply parses as the response model."""
    return lambda reply: readable(SimpleNamespace(raw=reply), response_model)


class UnreadableReply(RuntimeError):
    """An agent's reply could not be read as its output model."""

    fail_key = "ai_unreadable"


def readable(output, model) -> bool:
    """True when a CrewAI task output holds `model`: typed already, or a JSON object in
    the raw reply that validates."""
    if isinstance(getattr(output, "pydantic", None), model):
        return True
    data = json_object(getattr(output, "raw", None) or "")
    if data is None:
        return False
    try:
        model.model_validate(data)
    except Exception:
        return False
    return True


def readable_guardrail(model, label: str, then=None, problem: Problem | None = None):
    """A CrewAI guardrail: an unreadable reply is asked for once more (that call misses
    the cache, since an unreadable reply is never cached); a second unreadable reply
    raises UnreadableReply, which stops the run with a clear message, never empty data
    (owner, 2026-12-26). A readable output goes on to `then`, another guardrail, if any.
    Use with guardrail_max_retries of 1, plus what `then` needs. `problem` records the
    first unreadable reply, and that it was recovered when the second one reads."""
    state = {"unreadable": 0}

    # No return annotation: CrewAI checks it, and postponed annotations would fail that check.
    def guardrail(output):
        if readable(output, model):
            if state["unreadable"] and problem:
                problem.recovered()
            return then(output) if then else (True, output)
        state["unreadable"] += 1
        exc = UnreadableReply(
            f"The {label}'s reply could not be read"
            + (
                ", even after one retry without the cache. The run was stopped."
                if state["unreadable"] > 1
                else "."
            )
        )
        if problem:
            mark(exc, agent=agent_of(problem.agent))
            problem.failed(exc)
        if state["unreadable"] > 1:
            raise exc
        return False, (
            "Your reply could not be read as the required JSON object. Reply again with "
            "only that JSON object and no other text."
        )

    return guardrail


def _single_call(llm):
    """The LLM's `call` as one request. CrewAI wraps every provider's `call` so that a 429
    is sent up to three times, unseen by us: a daily limit would be asked again, and five
    tries would be fifteen. The budget does the retrying, so the wrapper is taken off."""
    method = getattr(type(llm), "call", None)
    if getattr(method, "_crewai_rate_limit_wrapped", False):
        return functools.partial(method.__wrapped__, llm)
    return llm.call


def wrap_llm(llm, budget: LlmBudget, node_for, models: dict | None = None):
    """Route an LLM instance's `call` through the budget. Calls that carry tools or
    functions are counted but never cached (a cached answer would skip tool side
    effects, such as storing this run's sources). A reply that does not hold its
    agent's output model (`models`: node -> model) or the call's `response_model` is
    never cached, and such a cached reply is ignored."""
    original = _single_call(llm)
    model = str(getattr(llm, "model", "unknown"))

    def call(
        messages,
        tools=None,
        callbacks=None,
        available_functions=None,
        from_task=None,
        from_agent=None,
        response_model=None,
        **kw,
    ):
        node = node_for(from_agent) or "unknown"
        prompt = json.dumps(messages, ensure_ascii=False, default=str)
        schema = getattr(response_model, "__name__", "") if response_model else ""
        cacheable = not tools and not available_functions
        expected = response_model or (models or {}).get(node)
        return budget.call(
            node,
            model,
            prompt,
            schema,
            lambda: original(
                messages,
                tools=tools,
                callbacks=callbacks,
                available_functions=available_functions,
                from_task=from_task,
                from_agent=from_agent,
                response_model=response_model,
                **kw,
            ),
            cacheable=cacheable,
            valid=_fits(expected) if hasattr(expected, "model_validate") else None,
        )

    llm.call = call
    return llm


def budgeted_ask(llm, budget: LlmBudget, valid=None):
    """A plain text call for roles that are not CrewAI agents (the review's Advocate
    and Skeptic, the Researcher): (node, system, user) -> reply. Goes through the same
    budget as the agents, so it is counted per node and run, cached, retried and stopped.
    `valid`: replies that fail it are never cached."""
    model, call = str(getattr(llm, "model", "unknown")), _single_call(llm)

    def ask(node: str, system: str, user: str) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        prompt = json.dumps(messages, ensure_ascii=False)
        return str(budget.call(node, model, prompt, "", lambda: call(messages), valid=valid))

    return ask
