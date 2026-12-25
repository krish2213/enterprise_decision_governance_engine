"""LLM quota guard: per-node and per-run call counts, a response cache keyed by a hash
of model, prompt and input, retries with backoff, and a daily budget guard that stops
a run cleanly before the free-tier quota runs out.

The quota day starts at midnight America/Los_Angeles (Google resets Gemini daily
quotas at midnight Pacific time), including across daylight-saving changes.
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

PROVIDER = "gemini"
QUOTA_TZ = ZoneInfo("America/Los_Angeles")  # needs tzdata on Windows (in requirements.txt)
_RETRYABLE = (
    "429",
    "rate limit",
    "resource exhausted",
    "too many requests",
    "503",
    "500",
    "unavailable",
    "timeout",
    "timed out",
    "overloaded",
)


class BudgetExceeded(RuntimeError):
    """The daily LLM budget is (nearly) spent; the run stops cleanly."""


class RunAborted(RuntimeError):
    """The run was stopped (for example a tool timed out); no further LLM calls."""


@dataclass
class BudgetConfig:
    daily_limit: int = 20
    safety_margin: int = 2
    # About 13 for a full run (11 measured in four live runs, 2026-12-25, plus outreach
    # and a Synthesizer retry) plus a margin of 3.
    min_calls_per_run: int = 16
    max_retries: int = 3
    base_delay: float = 2.0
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


def _retryable(e: Exception) -> bool:
    msg = f"{type(e).__name__}: {e}".lower()
    return any(s in msg for s in _RETRYABLE)


class LlmBudget:
    def __init__(
        self,
        repo,
        run_id: str | None,
        config: BudgetConfig | None = None,
        sleep=time.sleep,
        clock=None,
        monotonic=time.monotonic,
    ):
        self.repo, self.run_id = repo, run_id
        self.config = config or config_from_env()
        self._sleep = sleep
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._monotonic = monotonic
        self._recent: collections.deque[float] = collections.deque()  # request times
        self._rate_lock = threading.Lock()
        self.abort_reason: str | None = None

    def abort(self, reason: str) -> None:
        """Refuse every further LLM call for this run."""
        self.abort_reason = reason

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
        if self.abort_reason:
            raise RunAborted(self.abort_reason)
        if self.remaining() <= self.config.safety_margin:
            raise BudgetExceeded(
                f"Daily LLM budget nearly spent ({self.used_today()} of "
                f"{self.config.daily_limit} calls used today); stopped before node '{node}'."
            )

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
        with self._rate_lock:
            now = self._monotonic()
            while self._recent and now - self._recent[0] >= 60:
                self._recent.popleft()
            if len(self._recent) >= limit:
                wait = 60 - (now - self._recent[0])
                self._sleep(wait)
                now += wait
                while self._recent and now - self._recent[0] >= 60:
                    self._recent.popleft()
            self._recent.append(now)

    # ── calls ───────────────────────────────────────────────────────────────
    def call(self, node: str, model: str, prompt: str, input_text: str, fn, cacheable=True):
        if self.abort_reason:
            raise RunAborted(self.abort_reason)
        key = llm_cache_key(model, prompt, input_text)
        if cacheable:
            hit = self.repo.cache_get(key)
            if hit is not None:
                self.repo.record_usage(self.run_id, PROVIDER, node, "llm", 0, cached=True)
                return hit
        attempt = 0
        while True:
            self.check(node)
            self._throttle()
            try:
                result = fn()
            except Exception as e:
                self.repo.record_usage(self.run_id, PROVIDER, node, "llm", 1, cached=False)
                if attempt >= self.config.max_retries or not _retryable(e):
                    raise
                self._sleep(self.config.base_delay * (2**attempt))
                attempt += 1
                continue
            self.repo.record_usage(self.run_id, PROVIDER, node, "llm", 1, cached=False)
            if cacheable and isinstance(result, str):
                self.repo.cache_put(key, PROVIDER, {"model": model, "node": node}, result)
            return result


def wrap_llm(llm, budget: LlmBudget, node_for):
    """Route an LLM instance's `call` through the budget. Calls that carry tools or
    functions are counted but never cached (a cached answer would skip tool side
    effects, such as storing this run's sources)."""
    original = llm.call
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
        )

    llm.call = call
    return llm


def budgeted_ask(llm, budget: LlmBudget):
    """A plain text call for roles that are not CrewAI agents (the review's Advocate
    and Skeptic): (node, system, user) -> reply. Goes through the same budget as the
    agents, so it is counted per node and run, cached, retried and stopped."""
    model = str(getattr(llm, "model", "unknown"))

    def ask(node: str, system: str, user: str) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        prompt = json.dumps(messages, ensure_ascii=False)
        return budget.call(node, model, prompt, "", lambda: str(llm.call(messages)))

    return ask
