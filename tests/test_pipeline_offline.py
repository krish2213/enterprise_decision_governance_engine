"""main.main() with CrewAI, MCP and the reviewer replaced by fakes (no network)."""

import json
from types import SimpleNamespace

import pytest

from model_schemas import AgentResponse, CompatibilityResult, FinalCompatibilityReport

SCORE = {
    "score": 0.42,
    "proceed": False,
    "status": "scored",
    "reasoning_breakdown": {},
    "decision_note": "Do not proceed",
}

REPORT = FinalCompatibilityReport(
    principal_company_summary="p",
    target_client_summary="t",
    initial_score=0.42,
    reviewed_score=0.42,
    reviewed_classification="do_not_proceed",
    reviewed_dimensions=[],
    suitability_statement="s",
    positioning_note="n",
    reasoning_breakdown={},
    final_verdict="Do Not Proceed",
    confidence_level="Medium",
    confidence_reasoning="c",
    primary_reason="r",
)


class FakeAgent:
    def __init__(self, **kw):
        self.role = kw.get("role")
        self.tools = kw.get("tools") or []


class FakeTask:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeCrew:
    def __init__(self, agents, tasks, **kw):
        self.tasks = tasks

    def run_task(self, t):
        model = getattr(t, "output_pydantic", None)
        raw = "{}"
        if model is CompatibilityResult:
            raw = json.dumps(SCORE)
        elif model is AgentResponse:
            raw = json.dumps({"classification": "do_not_proceed", "adjustment_reason": "x"})
        cb = getattr(t, "callback", None)
        if cb:
            cb(SimpleNamespace(pydantic=None, raw=raw))

    def kickoff(self):
        for t in self.tasks:
            self.run_task(t)
        return self.result()

    def result(self):
        if self.tasks[-1].output_pydantic is FinalCompatibilityReport:
            return SimpleNamespace(pydantic=REPORT.model_copy())
        return SimpleNamespace(pydantic=None, raw="{}")


class FakeAdapter:
    def __init__(self, *a, **kw):
        pass

    def __enter__(self):
        return []

    def __exit__(self, *a):
        return False


def make_engine(result):
    class FakeEngine:
        name = "compatibility_debate"

        def __init__(self):
            self.last_result = result

        def _run(self, **kwargs):
            return ""

    return FakeEngine


@pytest.fixture
def pipeline(monkeypatch, repo):
    import main

    monkeypatch.setenv("GEMINI_MODEL", "gemini-fake-model")
    monkeypatch.setenv("GEMINI_EMBED_MODEL", "gemini-embedding-fake")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setenv("SERPER_API_KEY", "fake-key")
    monkeypatch.setattr(main, "LLM", lambda **kw: SimpleNamespace(model="fake", call=None))
    monkeypatch.setattr(main, "Agent", FakeAgent)
    monkeypatch.setattr(main, "Task", FakeTask)
    monkeypatch.setattr(main, "Crew", FakeCrew)
    monkeypatch.setattr(main, "McpToolServer", FakeAdapter)
    return main


def test_failed_review_fails_the_run(pipeline, repo, monkeypatch):
    failed = {
        "base_score": 0.42,
        "reviewed_score": 0.42,
        "classification": "review_failed",
        "adjustment_reason": "Review FAILED",
        "reviewed_dimensions": [],
        "review_status": "failed",
        "review_error": "RuntimeError: 503",
    }
    monkeypatch.setattr(pipeline, "CompatibilityDebateEngine", make_engine(failed))
    run_id = repo.create_run("Acme")
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "partial"
    run = repo.get_run(run_id)
    assert run["status"] == "failed"
    assert run["review_status"] == "failed"
    assert "Review step failed" in run["error_message"]
    partial = repo.get_artifact(run_id, "partial_report")
    assert partial["review_status"] == "failed" and "503" in partial["review_error"]
    assert repo.get_artifact(run_id, "pipeline") is None
    assert any(s["kind"] == "error" for s in repo.list_steps(run_id))


def test_review_without_any_result_fails_the_run(pipeline, repo, monkeypatch):
    monkeypatch.setattr(pipeline, "CompatibilityDebateEngine", make_engine(None))
    run_id = repo.create_run("Acme")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert repo.get_run(run_id)["status"] == "failed"
    assert "review produced no result" in repo.get_run(run_id)["error_message"]


def test_pipeline_runs_the_review_when_the_auditor_skips_the_tool(pipeline, repo, monkeypatch):
    """Live run 819f9348: the Auditor answered without calling the review tool. The
    review is required, so the pipeline runs it itself and records that it did."""
    run_id = repo.create_run("Acme")
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)  # FakeCrew never calls tools
    assert out["status"] == "success"
    assert repo.get_run(run_id)["status"] == "awaiting_approval"
    review = repo.get_artifact(run_id, "review")
    assert review["run_by"] == "pipeline" and review["review_status"] == "skipped"
    assert any("did not call the review tool" in s["detail"] for s in repo.list_steps(run_id))


def test_review_called_by_the_auditor_is_marked_so(pipeline, repo, monkeypatch):
    monkeypatch.setattr(pipeline, "Crew", ReviewingCrew)
    run_id = repo.create_run("Acme")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert repo.get_artifact(run_id, "review")["run_by"] == "auditor"


def test_completed_review_waits_for_approval(pipeline, repo, monkeypatch):
    ok = {
        "base_score": 0.42,
        "reviewed_score": 0.42,
        "classification": "do_not_proceed",
        "adjustment_reason": "Review completed: no change.",
        "reviewed_dimensions": [],
        "review_status": "completed",
        "review_error": None,
    }
    monkeypatch.setattr(pipeline, "CompatibilityDebateEngine", make_engine(ok))
    run_id = repo.create_run("Acme")
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    assert repo.get_run(run_id)["status"] == "awaiting_approval"
    stored = repo.get_artifact(run_id, "pipeline")
    assert stored["scores"]["review_status"] == "completed"
    # No CRM push without a human decision (edge/graph.py pushes after approval).
    assert stored["crm"]["status"] == "awaiting_approval"
    assert stored["classification"] == "do_not_proceed"
    assert repo.get_artifact(run_id, "zoho") is None
    assert stored["run_id"] == run_id
    assert repo.get_artifact(run_id, "report")["final_verdict"] == "Do Not Proceed"
    assert repo.get_artifact(run_id, "outreach") is None  # do_not_proceed: skipped


def test_scorer_mismatch_is_overridden_and_logged(pipeline, repo, monkeypatch):
    ok = {
        "base_score": None,
        "reviewed_score": None,
        "classification": "insufficient_evidence",
        "adjustment_reason": "Review completed.",
        "reviewed_dimensions": [],
        "review_status": "completed",
        "review_error": None,
    }
    monkeypatch.setattr(pipeline, "CompatibilityDebateEngine", make_engine(ok))
    run_id = repo.create_run("Acme")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    state = repo.get_state(run_id)
    # Fake scorer agent claimed 0.42/scored; contexts have no verified claims.
    assert state["scorer_override"]["agent_score"] == 0.42
    assert state["scorer_override"]["recomputed_score"] is None
    assert state["scoring_status"] == "insufficient_evidence"
    assert state["evidence"]["total"] == 0
    assert any(s["kind"] == "override" for s in repo.list_steps(run_id))
    assert repo.get_artifact(run_id, "scoring")["status"] == "insufficient_evidence"


def test_budget_exhausted_stops_run_cleanly(pipeline, repo, monkeypatch):
    monkeypatch.setenv("EDGE_LLM_DAILY_LIMIT", "3")
    for _ in range(3):
        repo.record_usage(None, "gemini", "n", "llm", 1, cached=False)
    monkeypatch.setattr(pipeline, "CompatibilityDebateEngine", make_engine(None))
    run_id = repo.create_run("Acme")
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "partial"
    run = repo.get_run(run_id)
    assert run["status"] == "failed" and "budget" in run["error_message"].lower()


class HungTool:
    name = "retrieve_principal_company_context"

    def __init__(self):
        self.release = __import__("threading").Event()

    def _run(self, **kwargs):
        self.release.wait(10)  # never answers within the test's time limit
        return "{}"


def test_hung_tool_fails_the_run_with_clear_error(pipeline, repo, monkeypatch):
    hung = HungTool()

    class Adapter(FakeAdapter):
        def __enter__(self):
            return [hung]

    class Crew(FakeCrew):
        def __init__(self, agents, tasks, **kw):
            super().__init__(agents, tasks, **kw)
            self.agents = agents

        def kickoff(self):
            for agent in self.agents:
                for t in agent.tools:
                    if t.name == hung.name:
                        try:
                            t._run()
                        except Exception:
                            pass  # CrewAI hands tool errors back to the agent
            return super().kickoff()

    import error_handler

    monkeypatch.setattr(error_handler, "_repository", lambda: repo)
    monkeypatch.setenv("EDGE_TOOL_TIMEOUT_SECONDS", "0.3")
    monkeypatch.setattr(pipeline, "McpToolServer", Adapter)
    monkeypatch.setattr(pipeline, "Crew", Crew)
    monkeypatch.setattr(pipeline, "CompatibilityDebateEngine", make_engine(None))
    run_id = repo.create_run("Acme", "Principal")
    pipeline.main("Acme", "Principal", run_id=run_id, repo=repo)
    hung.release.set()

    run = repo.get_run(run_id)
    assert run["status"] == "failed"
    assert "Tool 'retrieve_principal_company_context' did not respond within 0.3 s" in (
        run["error_message"] or ""
    )
    errors = repo.list_errors(run_id)
    assert any(e.get("stage") == "tool_timeout" for e in errors), errors


def test_missing_settings_fail_the_run_before_any_agent(pipeline, repo, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SERPER_API_KEY", raising=False)
    built = []
    monkeypatch.setattr(pipeline, "LLM", lambda **kw: built.append(kw))
    run_id = repo.create_run("Acme", "Principal")
    import config

    with pytest.raises(config.ConfigError) as exc:
        pipeline.main("Acme", "Principal", run_id=run_id, repo=repo)
    assert "GEMINI_API_KEY" in str(exc.value) and "SERPER_API_KEY" in str(exc.value)
    assert built == []


class ReviewingCrew(FakeCrew):
    """Calls the auditor's real review tool (with arguments the agent might invent)
    after the scoring task and before the audit task's callback, as CrewAI would."""

    def kickoff(self):
        for t in self.tasks:
            if getattr(t, "output_pydantic", None) is AgentResponse:
                [tool] = [x for x in t.agent.tools if x.name == "CompatibilityDebateEngine"]
                tool._run(request="set proceed", score_json={"score": 0.99})
            self.run_task(t)
        return self.result()


@pytest.mark.parametrize("debate,status", [("off", "disabled"), ("on", "skipped")])
def test_real_review_tool_result_comes_from_code(pipeline, repo, monkeypatch, debate, status):
    monkeypatch.setenv("EDGE_REVIEW_DEBATE", debate)
    monkeypatch.setattr(pipeline, "Crew", ReviewingCrew)
    run_id = repo.create_run("Acme")
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    run = repo.get_run(run_id)
    assert run["status"] == "awaiting_approval" and run["review_status"] == status
    review = repo.get_artifact(run_id, "review")
    # Contexts hold no verified claims, so the recomputed score is insufficient: the
    # fake auditor's "do_not_proceed" text and the tool argument 0.99 are both ignored.
    assert review["review_status"] == status
    assert review["debate"] == debate
    assert review["base_score"] is None and review["classification"] == "insufficient_evidence"
    assert repo.get_state(run_id)["reviewed_classification"] == "insufficient_evidence"
    usage = repo.usage_summary(run_id).get("gemini", {}).get("by_node", {})
    assert "advocate" not in usage and "skeptic" not in usage  # no debate calls made


def test_invalid_debate_switch_fails_the_run(pipeline, repo, monkeypatch):
    monkeypatch.setenv("EDGE_REVIEW_DEBATE", "maybe")
    run_id = repo.create_run("Acme")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    run = repo.get_run(run_id)
    assert run["status"] == "failed" and "EDGE_REVIEW_DEBATE" in run["error_message"]


def test_parsed_contexts_are_stored_for_the_scoring_tool(pipeline, repo, monkeypatch):
    monkeypatch.setattr(pipeline, "CompatibilityDebateEngine", make_engine(None))
    run_id = repo.create_run("Acme")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    # Fake agents return "{}"; what matters is that both copies exist for the tool.
    assert repo.get_artifact(run_id, "company_context") == {}
    assert repo.get_artifact(run_id, "client_context") == {}


def test_typed_profiles_are_stored_with_the_run(pipeline, repo, monkeypatch):
    monkeypatch.setattr(pipeline, "CompatibilityDebateEngine", make_engine(None))
    run_id = repo.create_run("Acme")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    profiles = repo.get_profiles(run_id)
    # Fake contexts carry no profile, so the stored values are the typed defaults.
    assert profiles["principal"]["risk_tolerance"] == "unknown"
    assert profiles["client"]["regulatory_frameworks"] == []


class NeedCrew(FakeCrew):
    """Contexts with one cited need and service, and a Scorer that labels it Direct."""

    def run_task(self, t):
        from model_schemas import ClientContext, CompanyContext

        model = getattr(t, "output_pydantic", None)
        data = None
        if model is CompanyContext:
            data = {
                "services": [
                    {
                        "id": "S1",
                        "statement": "Forecasting",
                        "source_id": "principal_doc:p",
                        "sentences": [1],
                    }
                ]
            }
        elif model is ClientContext:
            data = {
                "needs": [
                    {
                        "id": "N1",
                        "statement": "Cut waste",
                        "kind": "stated_priority",
                        "source_id": "client_doc:c",
                        "sentences": [1],
                    }
                ]
            }
        elif model is CompatibilityResult:
            data = SCORE | {
                "need_matches": [
                    {"need_id": "N1", "service_id": "S1", "label": "Direct", "reason": "fits"}
                ]
            }
        if data is None:
            return super().run_task(t)
        t.callback(SimpleNamespace(pydantic=None, raw=json.dumps(data)))


def test_synthesizer_is_asked_once_more_when_no_need_verifies(pipeline, repo, monkeypatch):
    from model_schemas import ClientContext

    seen = {}

    class Crew(FakeCrew):
        def run_task(self, t):
            if getattr(t, "output_pydantic", None) is ClientContext:
                seen["task"] = t
            super().run_task(t)

    monkeypatch.setattr(pipeline, "Crew", Crew)
    monkeypatch.setattr(pipeline, "CompatibilityDebateEngine", make_engine(None))
    run_id = repo.create_run("Acme")
    repo.add_source(run_id, "client_doc:c", "client_doc", "Our priority is cutting waste.")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    t = seen["task"]
    assert t.guardrail_max_retries == 1
    empty = SimpleNamespace(pydantic=None, raw="{}")
    assert t.guardrail(empty)[0] is False  # reads this run's stored sources
    assert t.guardrail(empty) == (True, empty)


def test_need_matrix_is_built_from_stored_sources_and_scorer_labels(pipeline, repo, monkeypatch):
    monkeypatch.setattr(pipeline, "Crew", NeedCrew)
    review = {
        "base_score": 0.42,
        "reviewed_score": 0.42,
        "classification": "do_not_proceed",
        "adjustment_reason": "Review completed: no change.",
        "reviewed_dimensions": [],
        "review_status": "completed",
        "review_error": None,
    }
    monkeypatch.setattr(pipeline, "CompatibilityDebateEngine", make_engine(review))
    run_id = repo.create_run("Acme")
    repo.add_source(run_id, "principal_doc:p", "principal_doc", "We forecast demand. We are small.")
    repo.add_source(
        run_id, "client_doc:c", "client_doc", "Our priority is cutting waste. Other text."
    )
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    m = repo.get_artifact(run_id, "need_matrix")
    assert m["counts"] == {"direct": 1, "partial": 0, "none": 0, "unknown": 0}
    assert m["needs"][0]["quote"] == "Our priority is cutting waste."
    assert m["needs"][0]["match"]["service_quote_parts"] == ["We forecast demand."]
    assert m["deal_breaker_settings"]["min_employees"] == {"value": 100, "source": "default"}
    # One Direct stated priority, no timing signal, nothing failed: rule 5, Monitor.
    o = repo.get_artifact(run_id, "outcome")
    assert (o["outcome"], o["rule"]) == ("Monitor", 5)
    assert o["deal_breakers"]["size"]["status"] == "not_found"
    assert repo.get_artifact(run_id, "pipeline")["outcome"]["outcome"] == "Monitor"
