from datetime import datetime, timedelta, timezone

import pytest

from edge.llm_budget import BudgetConfig, BudgetExceeded, LlmBudget, llm_cache_key, wrap_llm

CFG = BudgetConfig(
    daily_limit=5, safety_margin=1, min_calls_per_run=2, max_retries=2, base_delay=1.0
)


def make(repo, run_id=None, cfg=CFG, now=None):
    sleeps = []
    b = LlmBudget(
        repo,
        run_id or repo.create_run("A"),
        cfg,
        sleep=sleeps.append,
        clock=(lambda: now) if now else None,
    )
    return b, sleeps


def test_cache_key_depends_on_model_prompt_and_input():
    k = llm_cache_key("m", "p", "i")
    assert k == llm_cache_key("m", "p", "i")
    assert (
        len(
            {
                k,
                llm_cache_key("m2", "p", "i"),
                llm_cache_key("m", "p2", "i"),
                llm_cache_key("m", "p", "i2"),
            }
        )
        == 4
    )


def test_counts_calls_per_node_and_run(repo):
    b, _ = make(repo)
    b.call("scorer", "m", "p1", "", lambda: "a")
    b.call("scorer", "m", "p2", "", lambda: "b")
    b.call("reporter", "m", "p3", "", lambda: "c")
    u = repo.usage_summary(b.run_id)["gemini"]
    assert u["calls"] == 3 and u["by_node"] == {"scorer": 2, "reporter": 1}


def test_cache_hit_does_not_spend_quota(repo):
    b, _ = make(repo)
    calls = []
    for _ in range(3):
        assert b.call("n", "m", "p", "i", lambda: calls.append(1) or "out") == "out"
    assert len(calls) == 1
    u = repo.usage_summary(b.run_id)["gemini"]
    assert u["calls"] == 1 and u["cache_hits"] == 2


def test_uncacheable_calls_always_run(repo):
    b, _ = make(repo)
    calls = []
    b.call("n", "m", "p", "i", lambda: calls.append(1) or "x", cacheable=False)
    b.call("n", "m", "p", "i", lambda: calls.append(1) or "x", cacheable=False)
    assert len(calls) == 2


def test_retries_with_backoff_then_succeeds(repo):
    b, sleeps = make(repo)
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) < 3:
            raise RuntimeError("429 Too Many Requests")
        return "ok"

    assert b.call("n", "m", "p", "", flaky) == "ok"
    assert sleeps == [1.0, 2.0]
    assert repo.usage_summary(b.run_id)["gemini"]["units"] == 3  # every attempt counted


def test_non_retryable_error_raises_immediately(repo):
    b, sleeps = make(repo)
    with pytest.raises(ValueError):
        b.call("n", "m", "p", "", lambda: (_ for _ in ()).throw(ValueError("bad request")))
    assert sleeps == []


def test_retries_exhausted_raises(repo):
    b, sleeps = make(repo)
    with pytest.raises(RuntimeError):
        b.call("n", "m", "p", "", lambda: (_ for _ in ()).throw(RuntimeError("503 unavailable")))
    assert len(sleeps) == 2


def test_daily_guard_stops_before_limit(repo):
    b, _ = make(repo)  # limit 5, margin 1 → at most 4 calls today
    for i in range(4):
        b.call("n", "m", f"p{i}", "", lambda: "x")
    with pytest.raises(BudgetExceeded):
        b.call("n", "m", "p-last", "", lambda: "x")
    assert b.remaining() == 1


def test_daily_guard_counts_all_runs_today_only(repo):
    for _ in range(4):
        repo.record_usage(None, "gemini", "n", "llm", 1, cached=False)
    b, _ = make(repo)
    assert b.used_today() == 4  # usage from any run today counts
    tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
    b2, _ = make(repo, now=tomorrow)
    assert b2.used_today() == 0  # the window resets at the next Pacific midnight


def test_can_start_run(repo):
    b, _ = make(repo)
    assert b.can_start_run()
    for i in range(3):
        b.call("n", "m", f"p{i}", "", lambda: "x")
    assert not b.can_start_run()  # remaining 2, minus margin 1 < min 2
    assert "nearly spent" in b.start_refusal()


def test_min_calls_per_run_default_is_measured_plus_margin(monkeypatch):
    from edge.llm_budget import BudgetConfig, config_from_env

    monkeypatch.delenv("EDGE_LLM_MIN_CALLS_PER_RUN", raising=False)
    assert BudgetConfig().min_calls_per_run == 16
    assert config_from_env().min_calls_per_run == 16


def test_start_refusal_names_a_too_low_daily_limit(repo):
    from edge.llm_budget import BudgetConfig, LlmBudget

    b = LlmBudget(repo, None, config=BudgetConfig(daily_limit=15))
    assert b.limit_too_low()
    msg = b.start_refusal()
    assert "EDGE_LLM_DAILY_LIMIT (15)" in msg and "AI Studio" in msg
    ok = LlmBudget(repo, None, config=BudgetConfig(daily_limit=500))
    assert not ok.limit_too_low() and ok.start_refusal() is None


class FakeLLM:
    model = "fake-model"

    def __init__(self):
        self.n = 0

    def call(
        self,
        messages,
        tools=None,
        callbacks=None,
        available_functions=None,
        from_task=None,
        from_agent=None,
        response_model=None,
    ):
        self.n += 1
        return f"answer {self.n}"


def test_wrap_llm_caches_and_names_node(repo):
    b, _ = make(repo)
    llm = wrap_llm(FakeLLM(), b, node_for=lambda agent: "scorer")
    agent = object()
    assert llm.call([{"role": "user", "content": "hi"}], from_agent=agent) == "answer 1"
    assert llm.call([{"role": "user", "content": "hi"}], from_agent=agent) == "answer 1"
    assert repo.usage_summary(b.run_id)["gemini"]["by_node"] == {"scorer": 1}


def test_wrap_llm_does_not_cache_tool_calls(repo):
    b, _ = make(repo)
    llm = wrap_llm(FakeLLM(), b, node_for=lambda agent: "collector")
    tools = [{"name": "t"}]
    assert llm.call("x", tools=tools) == "answer 1"
    assert llm.call("x", tools=tools) == "answer 2"


UTC = timezone.utc


@pytest.mark.parametrize(
    "now, expected_start",
    [
        # Winter (PST, UTC-8): the quota day starts at 08:00 UTC.
        (datetime(2026, 1, 15, 7, 59, tzinfo=UTC), datetime(2026, 1, 14, 8, 0, tzinfo=UTC)),
        (datetime(2026, 1, 15, 8, 0, tzinfo=UTC), datetime(2026, 1, 15, 8, 0, tzinfo=UTC)),
        # Summer (PDT, UTC-7): the quota day starts at 07:00 UTC.
        (datetime(2026, 7, 15, 6, 59, tzinfo=UTC), datetime(2026, 7, 14, 7, 0, tzinfo=UTC)),
        (datetime(2026, 7, 15, 7, 0, tzinfo=UTC), datetime(2026, 7, 15, 7, 0, tzinfo=UTC)),
        # Spring forward, Sun 8 Mar 2026: the day starts in PST and lasts 23 hours.
        (datetime(2026, 3, 8, 12, 0, tzinfo=UTC), datetime(2026, 3, 8, 8, 0, tzinfo=UTC)),
        (datetime(2026, 3, 9, 6, 59, tzinfo=UTC), datetime(2026, 3, 8, 8, 0, tzinfo=UTC)),
        (datetime(2026, 3, 9, 7, 0, tzinfo=UTC), datetime(2026, 3, 9, 7, 0, tzinfo=UTC)),
        # Fall back, Sun 1 Nov 2026: the day starts in PDT and lasts 25 hours.
        (datetime(2026, 11, 2, 7, 30, tzinfo=UTC), datetime(2026, 11, 1, 7, 0, tzinfo=UTC)),
        (datetime(2026, 11, 2, 8, 0, tzinfo=UTC), datetime(2026, 11, 2, 8, 0, tzinfo=UTC)),
    ],
)
def test_quota_day_starts_at_pacific_midnight_across_dst(now, expected_start):
    from edge.llm_budget import quota_day_start

    start = quota_day_start(now)
    assert start == expected_start
    assert start.tzinfo is not None and start.utcoffset() == timedelta(0)  # stored as UTC


def test_daily_guard_resets_at_next_pacific_midnight(repo):
    from zoneinfo import ZoneInfo

    from edge.llm_budget import quota_day_start

    for _ in range(3):
        repo.record_usage(None, "gemini", "n", "llm", 1, cached=False)
    now = datetime.now(UTC)
    pacific = ZoneInfo("America/Los_Angeles")
    la = now.astimezone(pacific)
    # Wall-clock arithmetic: midnight of the next Pacific calendar day.
    next_midnight = datetime(la.year, la.month, la.day, tzinfo=pacific) + timedelta(days=1)
    just_before = next_midnight.astimezone(UTC) - timedelta(minutes=1)
    just_after = next_midnight.astimezone(UTC) + timedelta(minutes=1)
    assert quota_day_start(just_before) <= now
    b_before, _ = make(repo, now=just_before)
    b_after, _ = make(repo, now=just_after)
    assert b_before.used_today() >= 3
    assert b_after.used_today() == 0


def test_aborted_budget_refuses_further_calls(repo):
    from edge.llm_budget import RunAborted

    b, _ = make(repo)
    b.abort("Tool 'x' did not respond within 120 s.")
    called = []
    with pytest.raises(RunAborted, match="did not respond"):
        b.call("n", "m", "p", "", lambda: called.append(1) or "x")
    with pytest.raises(RunAborted):
        b.check("n")
    assert called == []


def test_quota_window_handles_dst_change():
    from datetime import datetime, timezone

    from edge.llm_budget import quota_window

    # US clocks go back on 1 Nov 2026: that Pacific day lasts 25 hours.
    start, reset = quota_window(datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc))
    assert start == datetime(2026, 11, 1, 7, 0, tzinfo=timezone.utc)  # 00:00 PDT
    assert reset == datetime(2026, 11, 2, 8, 0, tzinfo=timezone.utc)  # 00:00 PST


def test_calls_are_spaced_to_the_per_minute_limit(repo):
    t = [0.0]
    sleeps = []

    def sleep(s):
        sleeps.append(s)
        t[0] += s

    b = LlmBudget(
        repo,
        repo.create_run("A"),
        BudgetConfig(daily_limit=100, rpm_limit=2),
        sleep=sleep,
        monotonic=lambda: t[0],
    )
    for i in range(3):
        b.call("n", "m", f"p{i}", "", lambda: "ok")
    assert sleeps == [60.0]  # the third call waits until the first is a minute old
    t[0] += 30  # t=90: only the call at t=60 is inside the last minute
    b.call("n", "m", "p3", "", lambda: "ok")
    assert sleeps == [60.0]
    b.call("n", "m", "p4", "", lambda: "ok")  # third in the window: waits for t=60 to age out
    assert sleeps == [60.0, 30.0]


def test_cached_replies_do_not_count_toward_the_minute(repo):
    t = [0.0]
    sleeps = []
    b = LlmBudget(
        repo,
        repo.create_run("A"),
        BudgetConfig(daily_limit=100, rpm_limit=1),
        sleep=sleeps.append,
        monotonic=lambda: t[0],
    )
    b.call("n", "m", "same", "", lambda: "ok")
    b.call("n", "m", "same", "", lambda: "ok")  # cache hit
    assert sleeps == []


def test_rpm_limit_default_and_env(monkeypatch):
    from edge.llm_budget import config_from_env

    monkeypatch.delenv("EDGE_LLM_RPM_LIMIT", raising=False)
    assert config_from_env().rpm_limit == 15
    monkeypatch.setenv("EDGE_LLM_RPM_LIMIT", "0")  # 0 turns the limiter off
    assert config_from_env().rpm_limit == 0


# ── one shared limiter; 429s outlast a minute (independent review, 2026-12-26) ──


def test_default_retries_on_a_429_outlast_a_full_minute():
    cfg = BudgetConfig()
    waits = [cfg.base_delay * 2**i for i in range(cfg.max_retries)]
    assert sum(waits) > 60


def test_a_429_is_retried_past_a_minute_and_then_succeeds(repo):
    sleeps = []
    b = LlmBudget(
        repo, repo.create_run("A"), BudgetConfig(daily_limit=100, rpm_limit=0), sleep=sleeps.append
    )
    errors = iter([RuntimeError("429 RESOURCE_EXHAUSTED")] * 4)

    def fn():
        e = next(errors, None)
        if e:
            raise e
        return "ok"

    assert b.call("researcher", "m", "p", "", fn, cacheable=False) == "ok"
    assert sum(sleeps) > 60


def test_one_limiter_is_shared_by_every_budget_in_the_process(repo):
    t, sleeps = [0.0], []
    cfg = BudgetConfig(daily_limit=100, rpm_limit=2)
    first = LlmBudget(repo, repo.create_run("A"), cfg, sleep=sleeps.append, monotonic=lambda: t[0])
    second = LlmBudget(repo, repo.create_run("B"), cfg, sleep=sleeps.append, monotonic=lambda: t[0])
    first.call("n", "m", "p1", "", lambda: "x", cacheable=False)
    first.call("n", "m", "p2", "", lambda: "x", cacheable=False)
    second.call("n", "m", "p3", "", lambda: "x", cacheable=False)  # a new run, same minute
    assert sleeps == [60.0]


def test_a_429_in_the_research_loop_then_one_in_the_auditor_step(repo):
    """The Researcher's calls (budgeted_ask) and the Auditor's (wrap_llm) go through the
    same budget and limiter; a 429 in each is retried and both succeed."""
    from types import SimpleNamespace

    from edge.llm_budget import budgeted_ask

    t, sleeps = [0.0], []

    def sleep(s):
        sleeps.append(s)
        t[0] += s

    b = LlmBudget(
        repo, repo.create_run("A"), BudgetConfig(daily_limit=100, rpm_limit=15),
        sleep=sleep, monotonic=lambda: t[0],
    )  # fmt: skip
    failures = {"researcher": 1, "auditor": 1}

    def model_call(node):
        def call(messages, **kw):
            if failures[node]:
                failures[node] -= 1
                raise RuntimeError("429 Too Many Requests")
            return f"{node} ok"

        return call

    research_llm = SimpleNamespace(model="m", call=model_call("researcher"))
    auditor_llm = wrap_llm(
        SimpleNamespace(model="m", call=model_call("auditor")), b, lambda agent: "auditor"
    )
    assert budgeted_ask(research_llm, b)("researcher", "s", "u") == "researcher ok"
    assert auditor_llm.call([{"role": "user", "content": "note"}]) == "auditor ok"
    assert len(sleeps) == 2  # one backoff each
    usage = repo.usage_summary(b.run_id)["gemini"]["by_node"]
    assert usage == {"researcher": 2, "auditor": 2}  # every attempt counted


# ── malformed replies are never cached (independent review, 2026-12-26) ──────


def test_a_reply_that_fails_its_check_is_not_cached(repo):
    b, _ = make(repo, cfg=BudgetConfig(daily_limit=100))
    replies = iter(["not json", '{"ok": true}', "unused"])
    ok = lambda r: r.strip().startswith("{")  # noqa: E731
    assert b.call("n", "m", "p", "", lambda: next(replies), valid=ok) == "not json"
    assert b.call("n", "m", "p", "", lambda: next(replies), valid=ok) == '{"ok": true}'
    assert b.call("n", "m", "p", "", lambda: next(replies), valid=ok) == '{"ok": true}'  # cached


def test_a_malformed_reply_already_in_the_cache_is_ignored(repo):
    b, _ = make(repo, cfg=BudgetConfig(daily_limit=100))
    b.call("n", "m", "p", "", lambda: "garbage")  # cached by an older version
    ok = lambda r: r.startswith("{")  # noqa: E731
    assert b.call("n", "m", "p", "", lambda: "{}", valid=ok) == "{}"


def test_budgeted_ask_passes_its_check(repo):
    from types import SimpleNamespace

    from edge.llm_budget import budgeted_ask

    b, _ = make(repo, cfg=BudgetConfig(daily_limit=100))
    replies = iter(["oops", "{}"])
    llm = SimpleNamespace(model="m", call=lambda messages: next(replies))
    ask = budgeted_ask(llm, b, valid=lambda r: r.startswith("{"))
    assert ask("researcher", "s", "u") == "oops"
    assert ask("researcher", "s", "u") == "{}"  # the malformed reply was not cached


def test_wrap_llm_does_not_cache_a_reply_its_response_model_rejects(repo):
    from types import SimpleNamespace

    from pydantic import BaseModel

    class Out(BaseModel):
        x: int

    b, _ = make(repo, cfg=BudgetConfig(daily_limit=100))
    replies = iter(["no json here", '{"x": 1}'])
    llm = wrap_llm(
        SimpleNamespace(model="m", call=lambda messages, **kw: next(replies)), b, lambda a: "scorer"
    )
    assert llm.call([{"role": "user", "content": "q"}], response_model=Out) == "no json here"
    assert llm.call([{"role": "user", "content": "q"}], response_model=Out) == '{"x": 1}'


# ── unreadable CrewAI replies (owner, 2026-12-26: finish fix 8) ──────────────


def test_wrap_llm_does_not_cache_a_reply_its_agent_cannot_parse(repo):
    """CrewAI may call without a response_model; the agent's own output model is the check."""
    from types import SimpleNamespace

    from pydantic import BaseModel

    class Out(BaseModel):
        x: int

    b, _ = make(repo, cfg=BudgetConfig(daily_limit=100))
    replies = iter(["Thought: done. Final Answer: not json", 'Final Answer: {"x": 1}', "unused"])
    llm = wrap_llm(
        SimpleNamespace(model="m", call=lambda messages, **kw: next(replies)),
        b,
        lambda a: "scorer",
        models={"scorer": Out},
    )
    q = [{"role": "user", "content": "q"}]
    assert llm.call(q) == "Thought: done. Final Answer: not json"  # returned, not cached
    assert llm.call(q) == 'Final Answer: {"x": 1}'  # asked again, then cached
    assert llm.call(q) == 'Final Answer: {"x": 1}'  # from the cache


def test_readable_guardrail_retries_once_then_stops_the_run():
    from types import SimpleNamespace

    from pydantic import BaseModel

    from edge.llm_budget import UnreadableReply, readable_guardrail

    class Out(BaseModel):
        x: int

    check = readable_guardrail(Out, "Lead Scoring Model")
    bad = SimpleNamespace(pydantic=None, raw="I could not decide.")
    ok, feedback = check(bad)
    assert ok is False and "could not be read" in feedback and "JSON" in feedback
    with pytest.raises(UnreadableReply) as e:
        check(bad)
    assert str(e.value) == (
        "The Lead Scoring Model's reply could not be read, even after one retry without the "
        "cache. The run was stopped."
    )


def test_readable_guardrail_passes_readable_output_on():
    from types import SimpleNamespace

    from pydantic import BaseModel

    from edge.llm_budget import readable_guardrail

    class Out(BaseModel):
        x: int

    good = SimpleNamespace(pydantic=None, raw='Here it is: {"x": 2}')
    assert readable_guardrail(Out, "Agent")(good) == (True, good)
    typed = SimpleNamespace(pydantic=Out(x=3), raw="")
    assert readable_guardrail(Out, "Agent")(typed) == (True, typed)
    then = readable_guardrail(Out, "Agent", then=lambda o: (False, "need retry"))
    assert then(good) == (False, "need retry")
