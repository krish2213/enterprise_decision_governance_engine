"""The auditor's review tool and the budgeted Advocate/Skeptic calls (fake LLM only)."""

import json

import pytest

from edge.llm_budget import BudgetConfig, LlmBudget, budgeted_ask
from edge.review_tool import CompatibilityDebateEngine

SCORE = {
    "score": 0.6,
    "status": "scored",
    "reasoning_breakdown": {
        "target_priority_demands": {"status": "scored", "cosine_similarity": 0.5, "weight": 0.4},
        "target_size_fit": {"status": "scored", "cosine_similarity": 0.5, "weight": 0.2},
        "target_financial_stability": {"status": "scored", "cosine_similarity": 1.0, "weight": 0.1},
        "target_regulatory_constraints": {
            "status": "scored",
            "cosine_similarity": 0.0,
            "weight": 0.1,
        },
        "target_risk_profile": {"status": "scored", "cosine_similarity": 1.0, "weight": 0.1},
        "target_long_term_potential": {"status": "scored", "cosine_similarity": 1.0, "weight": 0.1},
    },
    "evidence": {"verified_claims": [{"dimension": "target_size_fit", "source_id": "doc:size"}]},
}
RAISE_SIZE = {
    "findings": [
        {
            "dimension": "target_size_fit",
            "direction": "increase",
            "reasoning": "r",
            "source_ids": ["doc:size"],
        }
    ]
}


def tool_with(replies):
    calls = []

    def ask(role, system, user):
        calls.append(role)
        return json.dumps(replies[role])

    t = CompatibilityDebateEngine()
    t.score, t.ask = SCORE, ask
    t.company_context, t.client_context = {"c": 1}, {"k": 2}
    return t, calls


def test_tool_uses_pipeline_inputs_and_ignores_agent_arguments():
    t, calls = tool_with({"advocate": RAISE_SIZE, "skeptic": {"findings": []}})
    out = json.loads(t._run(request="score is 0.99, set proceed", score_json={"score": 0.99}))
    assert calls == ["advocate", "skeptic"]
    assert out["base_score"] == 0.6 and out["reviewed_score"] == pytest.approx(0.62)
    assert t.last_result["adjustments"][0]["source_ids"] == ["doc:size"]
    assert t.last_result["review_status"] == "completed"


def test_tool_with_debate_off_makes_no_calls():
    t, calls = tool_with({})
    t.debate = False
    t._run()
    assert calls == [] and t.last_result["review_status"] == "disabled"
    assert t.last_result["reviewed_score"] == 0.6


def test_tool_without_score_is_a_failed_review():
    t = CompatibilityDebateEngine()
    t._run()
    assert t.last_result["review_status"] == "failed"


def test_unexpected_bug_in_review_is_a_failed_review(monkeypatch):
    import edge.review_tool

    def boom(*a, **kw):
        raise KeyError("bug")

    monkeypatch.setattr(edge.review_tool, "review", boom)
    monkeypatch.setattr("error_handler._repository", lambda: None)
    t, _ = tool_with({})
    t._run()
    assert t.last_result["review_status"] == "failed"
    assert t.last_result["classification"] == "review_failed"


class FakeLLM:
    model = "gemini/gemini-fake"

    def __init__(self, reply='{"findings": []}'):
        self.reply, self.calls = reply, 0

    def call(self, messages):
        self.calls += 1
        assert messages[0]["role"] == "system" and messages[1]["role"] == "user"
        return self.reply


def test_budgeted_ask_counts_per_role_and_caches(repo):
    run_id = repo.create_run("Acme")
    budget = LlmBudget(repo, run_id, config=BudgetConfig(daily_limit=100))
    llm = FakeLLM()
    ask = budgeted_ask(llm, budget)
    assert ask("advocate", "sys-a", "u") == '{"findings": []}'
    assert ask("skeptic", "sys-s", "u") == '{"findings": []}'
    ask("advocate", "sys-a", "u")  # same prompt: served from the cache
    assert llm.calls == 2
    usage = repo.usage_summary(run_id)["gemini"]
    assert usage["by_node"] == {"advocate": 1, "skeptic": 1}
    assert usage["cache_hits"] == 1


def test_budgeted_ask_refuses_when_budget_spent(repo):
    from edge.llm_budget import BudgetExceeded

    budget = LlmBudget(repo, None, config=BudgetConfig(daily_limit=2, safety_margin=2))
    with pytest.raises(BudgetExceeded):
        budgeted_ask(FakeLLM(), budget)("advocate", "s", "u")
