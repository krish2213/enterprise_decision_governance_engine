"""CompatibilityDebateEngine with a fake reviewer team (no network)."""

import asyncio
from types import SimpleNamespace

import pytest

SCORE = {
    "score": 0.4,
    "proceed": False,
    "status": "scored",
    "reasoning_breakdown": {
        "target_priority_demands": {"status": "scored", "weighted_score": 0.25, "weight": 0.4},
        "target_size_fit": {"status": "scored", "weighted_score": 0.05, "weight": 0.2},
        "target_financial_stability": {"status": "scored", "weighted_score": 0.05, "weight": 0.1},
        "target_regulatory_constraints": {
            "status": "scored",
            "weighted_score": 0.02,
            "weight": 0.1,
        },
        "target_risk_profile": {"status": "scored", "weighted_score": 0.01, "weight": 0.1},
        "target_long_term_potential": {"status": "scored", "weighted_score": 0.02, "weight": 0.1},
    },
}


class FakeTeam:
    def __init__(self, contents=None, exc=None):
        self.contents, self.exc = contents or [], exc

    async def run_stream(self, task):
        if self.exc:
            raise self.exc
        yield SimpleNamespace(messages=[SimpleNamespace(content=c) for c in self.contents])


@pytest.fixture
def engine():
    from autogen_bridge import CompatibilityDebateEngine

    return CompatibilityDebateEngine()


def _run(engine, team, monkeypatch):
    monkeypatch.setattr(type(engine), "_build_team", lambda self, *a: (team, "prompt"))
    return asyncio.run(engine._run_autogen_logic({}, {}, SCORE))


def test_reviewer_exception_yields_failed_review(engine, monkeypatch):
    out = _run(engine, FakeTeam(exc=RuntimeError("503 upstream")), monkeypatch)
    assert out["review_status"] == "failed"
    assert out["classification"] == "review_failed"
    assert engine.last_result["review_status"] == "failed"
    assert "no adjustments" not in out["adjustment_reason"].lower()


def test_reviewer_garbage_yields_failed_review(engine, monkeypatch):
    out = _run(engine, FakeTeam(["Sure! The score looks fine."]), monkeypatch)
    assert out["review_status"] == "failed"


def test_reviewer_findings_applied(engine, monkeypatch):
    msg = '{"findings": [{"dimension": "target_size_fit", "direction": "increase", "reasoning": "r"}]}'
    out = _run(engine, FakeTeam(["task text", msg]), monkeypatch)
    assert out["review_status"] == "completed"
    assert out["reviewed_score"] == pytest.approx(0.5)
    assert out["reviewed_dimensions"] == ["target_size_fit"]


def test_reviewer_calls_counted_for_run(engine, monkeypatch, repo):
    import edge.repository

    monkeypatch.setattr(edge.repository, "get_repository", lambda url=None: repo)
    run_id = repo.create_run("Acme")
    engine.run_id = run_id
    team = FakeTeam(['{"findings": []}'])

    async def stream(task):
        yield SimpleNamespace(
            messages=[
                SimpleNamespace(content="task", source="user"),
                SimpleNamespace(content='{"findings": []}', source="Reviewer"),
            ]
        )

    team.run_stream = stream
    _run(engine, team, monkeypatch)
    assert repo.usage_summary(run_id)["groq"]["by_node"] == {"reviewer": 1}
