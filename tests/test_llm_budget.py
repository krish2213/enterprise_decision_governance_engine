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
    assert b2.used_today() == 0  # the window resets at the next UTC midnight


def test_can_start_run(repo):
    b, _ = make(repo)
    assert b.can_start_run()
    for i in range(3):
        b.call("n", "m", f"p{i}", "", lambda: "x")
    assert not b.can_start_run()  # remaining 2, minus margin 1 < min 2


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
