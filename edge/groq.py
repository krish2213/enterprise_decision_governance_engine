"""Groq client for the cross-check (decision 0012): one chat call through Groq's
OpenAI-compatible endpoint, kept inside the free-plan limits in GroqSettings.

Every request is counted per run under provider "groq" (node "cross_check"), its tokens
under "groq_tokens"; the daily caps read those counts (quota day as for Gemini). Each
request is sized to stay under GROQ_MAX_REQUEST_TOKENS including the reply and the
reasoning, and requests are spaced so a minute never exceeds GROQ_RPM_LIMIT requests or
GROQ_TPM_LIMIT tokens. No package beyond `requests` (already a dependency)."""

from __future__ import annotations

import collections
import threading
import time
from datetime import datetime, timezone

from edge import stop
from edge.calls import Problem, elapsed_ms
from edge.llm_budget import quota_day_start

PROVIDER = "groq"
TOKENS = "groq_tokens"
NODE = "cross_check"
URL = "https://api.groq.com/openai/v1/chat/completions"


class GroqUnavailable(RuntimeError):
    """Groq could not answer within its limits; the claims stay unchecked."""


class VerdictCache:
    """Cross-check verdicts in the run database's response cache, by claim and model."""

    def __init__(self, repo):
        self.repo = repo

    def get(self, key: str):
        return self.repo.cache_get(key)

    def put(self, key: str, verdict) -> None:
        self.repo.cache_put(
            key,
            PROVIDER,
            {"node": NODE},
            {"supported": verdict.supported, "reason": verdict.reason},
        )


class GroqAsk:
    def __init__(
        self,
        settings,
        repo,
        run_id,
        http=None,
        sleep=None,
        monotonic=time.monotonic,
        clock=None,
        deadline: float | None = None,
    ):
        self.s, self.repo, self.run_id = settings, repo, run_id
        self._http = http
        # A wait ends at once when the run is asked to stop.
        self._sleep = sleep or (lambda seconds: stop.wait(repo, run_id, seconds))
        self._monotonic = monotonic
        self._problems: dict[str, Problem] = {}  # one error row per cause
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        # [sent at, tokens]: the reservation, replaced by the tokens Groq reports it used
        # (live run f10b479e reserved 5,000 a request, used about 2,200, and so waited a
        # minute before each of its 8 requests).
        self._recent: collections.deque[list] = collections.deque()
        # monotonic time after which no request starts and no wait begins (the
        # cross-check's time limit)
        self.deadline = deadline
        self._lock = threading.Lock()

    def _format(self, schema: dict | None) -> dict:
        """Strict structured output (Groq docs, checked by the owner 2026-12-25: supported
        for openai/gpt-oss-120b); plain JSON mode only when no schema is given."""
        if schema is not None:
            return {
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "verdicts", "strict": True, "schema": schema},
                }
            }
        return {"response_format": {"type": "json_object"}}

    @property
    def prompt_tokens(self) -> int:
        """Room for the prompt in one request: the rest is kept for reply and reasoning."""
        return self.s.max_request_tokens - self.s.max_output_tokens

    def _daily_check(self, tokens: int) -> None:
        since = quota_day_start(self._clock())
        used = self.repo.usage_units_since(PROVIDER, since)
        if used >= self.s.rpd:
            raise GroqUnavailable(f"daily Groq request limit reached ({used} of {self.s.rpd})")
        spent = self.repo.usage_units_since(TOKENS, since)
        if spent + tokens > self.s.tpd:
            raise GroqUnavailable(f"daily Groq token limit reached ({spent} of {self.s.tpd})")

    def _space(self, tokens: int) -> list:
        """Wait until this request fits the per-minute request and token limits; never
        past the deadline. Returns the request's entry, so its real usage can replace the
        reservation."""
        with self._lock:
            while True:
                now = self._monotonic()
                if self.deadline is not None and now >= self.deadline:
                    raise GroqUnavailable("the cross-check's time limit was reached")
                while self._recent and now - self._recent[0][0] >= 60:
                    self._recent.popleft()
                used = sum(t for _, t in self._recent)
                if len(self._recent) < self.s.rpm and used + tokens <= self.s.tpm:
                    entry = [now, tokens]
                    self._recent.append(entry)
                    return entry
                wait = 60 - (now - self._recent[0][0]) + 0.5
                if self.deadline is not None and now + wait >= self.deadline:
                    raise GroqUnavailable(
                        "the cross-check's time limit was reached (Groq's per-minute limit "
                        f"needs a {wait:.0f} s wait)"
                    )
                self._sleep(wait)

    def __call__(
        self, system: str, user: str, prompt_tokens: int, schema: dict | None = None
    ) -> str:
        budget = prompt_tokens + self.s.max_output_tokens
        if budget > self.s.max_request_tokens:
            raise GroqUnavailable("request would exceed GROQ_MAX_REQUEST_TOKENS")
        stop.check(self.repo, self.run_id)
        self._daily_check(budget)
        entry = self._space(budget)
        http = self._http
        if http is None:
            import requests

            http = requests
        started, t0 = datetime.now(timezone.utc), time.perf_counter()
        status = None
        try:
            try:
                r = http.post(
                    URL,
                    headers={"Authorization": f"Bearer {self.s.api_key}"},
                    json={
                        "model": self.s.model,
                        "messages": [
                            {"role": "system", "content": system},
                            {"role": "user", "content": user},
                        ],
                        "max_completion_tokens": self.s.max_output_tokens,
                        "reasoning_effort": self.s.reasoning_effort,
                        "include_reasoning": False,  # only the answer comes back
                        "temperature": 0,
                        **self._format(schema),
                    },
                    timeout=self.s.timeout_seconds,
                )
            except Exception as e:
                raise GroqUnavailable(f"Groq request failed: {type(e).__name__}") from e
            status = r.status_code
            if status != 200:
                # The status only: Groq's error body may echo the request.
                raise GroqUnavailable(f"Groq answered HTTP {status}")
            content = self._content(r, entry, budget)
        except Exception as e:
            self._record(started, t0, "failed", status, self._problem(e))
            raise
        self._record(started, t0, "ok", status, None)
        return content

    def _record(self, started, t0: float, state: str, status: int | None, error_id) -> None:
        self.repo.record_usage(
            self.run_id,
            PROVIDER,
            NODE,
            "llm",
            1,
            False,
            model=self.s.model,
            started_at=started,
            duration_ms=elapsed_ms(t0),
            attempt=1,
            status=state,
            http_status=status,
            error_id=error_id,
        )

    def _problem(self, exc: Exception) -> int | None:
        cause = f"{type(exc).__name__}: {exc}"
        if cause not in self._problems:
            self._problems[cause] = Problem(self.repo, self.run_id, NODE, NODE)
        return self._problems[cause].failed(exc)

    def _content(self, r, entry: list, budget: int) -> str:
        """The reply's text; the tokens Groq says it used are counted either way."""
        data = r.json()
        used = int(((data.get("usage") or {}).get("total_tokens")) or budget)
        with self._lock:
            entry[1] = used
        self.repo.record_usage(self.run_id, TOKENS, NODE, "tokens", used, cached=False)
        choice = (data.get("choices") or [{}])[0]
        content = ((choice.get("message") or {}).get("content")) or ""
        finish = choice.get("finish_reason")
        if not content.strip():
            raise GroqUnavailable(f"Groq returned no answer (finish reason: {finish})")
        if finish == "length":  # the JSON is cut off; say so rather than "unreadable"
            raise GroqUnavailable("Groq's reply was cut off (finish reason: length)")
        return content
