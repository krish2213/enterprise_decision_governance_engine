"""main.main() with CrewAI, MCP and the review's LLM replaced by fakes (no network).

Flow (decision 0012): context and need matching (stage 1), the outcome decided by code,
the review as a code step, the Auditor's approver note and the Reporter's report
(stage 2), outreach only for Pursue or Qualify Further."""

import json
from types import SimpleNamespace

import pytest

from edge.activity import lines
from edge.failures import FAIL_TEXT
from edge.outcome import RUBRIC_VERSION
from model_schemas import (
    ApproverNote,
    ClientContext,
    CompanyContext,
    ExecutiveReport,
    NeedMatchResult,
)

NOTE = {"note": "The outcome rests on one stated priority.", "verify_first": ["Headcount"]}
REPORT = {
    "principal_company_summary": "p",
    "target_client_summary": "t",
    "suitability_statement": "s",
    "positioning_note": "n",
}
NO_CHALLENGES = json.dumps({"challenges": []})

PRINCIPAL_TEXT = "We forecast demand. We are small."
CLIENT_TEXT = "Our priority is cutting waste. Other text."


class FakeAgent:
    def __init__(self, **kw):
        self.role = kw.get("role")
        self.tools = kw.get("tools") or []


class FakeTask:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeCrew:
    """Answers each task by its output model; every Task built is kept in `seen`."""

    seen: list = []
    answers: dict = {}

    def __init__(self, agents, tasks, **kw):
        self.agents = agents
        self.tasks = tasks
        FakeCrew.seen.extend(tasks)

    def data_for(self, model):
        if model in self.answers:
            answer = self.answers[model]
            # A list answers one call each (the last one repeats); a str is a raw reply.
            if isinstance(answer, list):
                return answer.pop(0) if len(answer) > 1 else answer[0]
            return answer
        if model is ApproverNote:
            return NOTE
        if model is ExecutiveReport:
            return REPORT
        return {}

    def run_task(self, t):
        cb = getattr(t, "callback", None)
        if cb:
            data = self.data_for(getattr(t, "output_pydantic", None))
            cb(
                SimpleNamespace(
                    pydantic=None, raw=data if isinstance(data, str) else json.dumps(data)
                )
            )

    def kickoff(self):
        for t in self.tasks:
            self.run_task(t)
        return SimpleNamespace(pydantic=None, raw="{}")


NEED_ANSWERS = {
    CompanyContext: {
        "services": [
            {
                "id": "S1",
                "statement": "Forecasting",
                "source_id": "principal_doc:p",
                "sentences": [1],
            }
        ]
    },
    ClientContext: {
        "needs": [
            {
                "id": "N1",
                "statement": "Cut waste",
                "kind": "stated_priority",
                "source_id": "client_doc:c",
                "sentences": [1],
            }
        ]
    },
    NeedMatchResult: {
        "need_matches": [{"need_id": "N1", "service_id": "S1", "label": "Direct", "reason": "fits"}]
    },
}


class FakeAdapter:
    def __init__(self, *a, **kw):
        pass

    def __enter__(self):
        return []

    def __exit__(self, *a):
        return False


class FakeAsk:
    """The review's Advocate and Skeptic: replies by role, calls recorded."""

    def __init__(self, replies=None, error=None):
        self.replies = replies or {}
        self.error = error
        self.calls = []

    def __call__(self, role, system, user):
        self.calls.append((role, user))
        if self.error:
            raise self.error
        return self.replies.get(role, NO_CHALLENGES)


@pytest.fixture
def pipeline(monkeypatch, repo):
    import main

    monkeypatch.setenv("GEMINI_MODEL", "gemini-fake-model")
    monkeypatch.setenv("GEMINI_EMBED_MODEL", "gemini-embedding-fake")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setenv("SERPER_API_KEY", "fake-key")
    monkeypatch.setenv("EDGE_RESEARCH", "off")  # the Researcher has its own tests
    monkeypatch.setattr(main, "LLM", lambda **kw: SimpleNamespace(model="fake", call=None))
    monkeypatch.setattr(main, "Agent", FakeAgent)
    monkeypatch.setattr(main, "Task", FakeTask)
    monkeypatch.setattr(FakeCrew, "seen", [])
    monkeypatch.setattr(FakeCrew, "answers", {})
    monkeypatch.setattr(main, "Crew", FakeCrew)
    monkeypatch.setattr(main, "McpToolServer", FakeAdapter)
    ask = FakeAsk()
    monkeypatch.setattr(main, "budgeted_ask", lambda llm, budget, valid=None: ask)
    main.fake_ask = ask
    return main


def with_need(monkeypatch, repo):
    """A run whose stored sources verify one need (N1) and one service (S1), labelled Direct."""
    monkeypatch.setattr(FakeCrew, "answers", dict(NEED_ANSWERS))
    run_id = repo.create_run("Acme")
    repo.add_source(run_id, "principal_doc:p", "principal_doc", PRINCIPAL_TEXT)
    repo.add_source(run_id, "client_doc:c", "client_doc", CLIENT_TEXT)
    return run_id


def test_need_matrix_outcome_review_note_and_report_are_stored(pipeline, repo, monkeypatch):
    run_id = with_need(monkeypatch, repo)
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    assert repo.get_run(run_id)["status"] == "awaiting_approval"
    m = repo.get_artifact(run_id, "need_matrix")
    assert m["counts"] == {"direct": 1, "partial": 0, "none": 0, "unknown": 0}
    assert m["needs"][0]["quote"] == "Our priority is cutting waste."
    assert m["needs"][0]["match"]["service_quote_parts"] == ["We forecast demand."]
    assert m["deal_breaker_settings"]["min_employees"] == {"value": 100, "source": "default"}
    # One Direct stated priority, no timing signal, nothing failed: rule 5, Monitor.
    o = repo.get_artifact(run_id, "outcome")
    assert (o["outcome"], o["rule"]) == ("Monitor", 5)
    assert o["rubric_version"] == RUBRIC_VERSION
    review = repo.get_artifact(run_id, "review")
    assert review["review_status"] == "completed" and review["disputed"] == []
    assert [c[0] for c in pipeline.fake_ask.calls] == ["advocate", "skeptic"]
    report = repo.get_artifact(run_id, "report")
    assert report["outcome"] == "Monitor" and report["rule"] == 5
    assert report["approver_note"] == NOTE and report["check_status"] == "Not cross-checked"
    assert report["suitability_statement"] == "s"
    stored = repo.get_artifact(run_id, "pipeline")
    assert stored["outcome"]["outcome"] == "Monitor" and stored["run_id"] == run_id
    assert stored["review"]["status"] == "completed"
    # No CRM push without a human decision (edge/graph.py pushes after approval).
    assert stored["crm"]["status"] == "awaiting_approval"
    assert repo.get_artifact(run_id, "zoho") is None
    assert repo.get_artifact(run_id, "outreach") is None  # Monitor: no outreach


def test_review_and_notes_receive_untrusted_text_wrapped(pipeline, repo, monkeypatch):
    run_id = with_need(monkeypatch, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    [(_, prompt)] = [c for c in pipeline.fake_ask.calls if c[0] == "advocate"]
    assert prompt.count("<untrusted_data") == 3  # two sources and the findings block
    [audit] = [t for t in FakeCrew.seen if getattr(t, "output_pydantic", None) is ApproverNote]
    [report] = [t for t in FakeCrew.seen if getattr(t, "output_pydantic", None) is ExecutiveReport]
    for task in (audit, report):
        assert "<untrusted_data" in task.description and "derived_findings" in task.description


def test_an_accepted_challenge_disputes_the_need_and_decides_again(pipeline, repo, monkeypatch):
    run_id = with_need(monkeypatch, repo)
    challenge = {
        "item": "N1",
        "reason": "The principal says it is small.",
        "source_id": "principal_doc:p",
        "sentences": [2],
    }
    pipeline.fake_ask.replies = {"skeptic": json.dumps({"challenges": [challenge]})}
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    review = repo.get_artifact(run_id, "review")
    assert review["disputed"] == ["N1"]
    assert review["accepted"][0]["quote"] == "We are small."
    o = repo.get_artifact(run_id, "outcome")
    # Without its only Direct stated priority the lead cannot be Pursue or Monitor.
    assert o["disputed"] == ["N1"] and (o["outcome"], o["rule"]) != ("Monitor", 5)
    assert repo.get_state(run_id)["initial_outcome"]["outcome"] == "Monitor"
    assert repo.get_artifact(run_id, "report")["outcome"] == o["outcome"]


def test_failed_review_fails_the_run(pipeline, repo, monkeypatch):
    run_id = with_need(monkeypatch, repo)
    pipeline.fake_ask.error = RuntimeError("503 Service Unavailable")
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "failed"
    run = repo.get_run(run_id)
    assert run["status"] == "failed" and run["review_status"] == "failed"
    assert (run["fail_reason"], run["failed_agent"]) == ("review_failed", "advocate")
    assert run["error_message"] == FAIL_TEXT["review_failed"]
    [error] = repo.list_errors(run_id)  # one problem, one row
    assert run["error_id"] == error["error_id"] and "503" in error["error_message"]
    assert repo.get_artifact(run_id, "pipeline") is None
    assert repo.get_artifact(run_id, "report") is None
    assert any(s["kind"] == "error" for s in repo.list_steps(run_id))


def test_unparseable_review_reply_fails_the_run(pipeline, repo, monkeypatch):
    run_id = with_need(monkeypatch, repo)
    pipeline.fake_ask.replies = {"advocate": "I agree with everything."}
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    run = repo.get_run(run_id)
    assert run["status"] == "failed" and run["review_status"] == "failed"


def test_review_off_is_recorded_as_disabled_without_llm_calls(pipeline, repo, monkeypatch):
    monkeypatch.setenv("EDGE_REVIEW_DEBATE", "off")
    run_id = with_need(monkeypatch, repo)
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    assert repo.get_run(run_id)["review_status"] == "disabled"
    assert pipeline.fake_ask.calls == []


def test_missing_outcome_fails_the_run(pipeline, repo, monkeypatch):
    def broken(*a, **kw):
        raise ValueError("matrix could not be built")

    import error_handler

    monkeypatch.setattr(error_handler, "_repository", lambda: repo)
    run_id = with_need(monkeypatch, repo)
    monkeypatch.setattr(pipeline, "build_need_matrix", broken)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    run = repo.get_run(run_id)
    assert run["status"] == "failed"
    [error] = repo.list_errors(run_id)
    assert error["stage"] == "need_matching" and run["error_id"] == error["error_id"]
    assert (run["fail_reason"], run["failed_agent"]) == ("unknown", "scorer")
    assert pipeline.fake_ask.calls == []  # no review without an outcome


def test_unreadable_approver_note_fails_the_run(pipeline, repo, monkeypatch):
    run_id = with_need(monkeypatch, repo)
    FakeCrew.answers[ApproverNote] = {"note": ""}
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    run = repo.get_run(run_id)
    assert run["status"] == "failed"
    assert run["fail_reason"] == "ai_unreadable"


@pytest.mark.parametrize(
    "label,outcome,drafted",
    [
        ("Direct", "Monitor", False),
        ("Partial", "Qualify Further", True),
        ("None", "Do Not Pursue", False),
    ],
)
def test_outreach_is_drafted_only_for_pursue_or_qualify_further(
    pipeline, repo, monkeypatch, label, outcome, drafted
):
    from model_schemas import OutreachReport

    run_id = with_need(monkeypatch, repo)
    FakeCrew.answers[NeedMatchResult] = {
        "need_matches": [{"need_id": "N1", "service_id": "S1", "label": label, "reason": "r"}]
    }
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert repo.get_artifact(run_id, "outcome")["outcome"] == outcome
    built = [t for t in FakeCrew.seen if getattr(t, "output_pydantic", None) is OutreachReport]
    assert bool(built) is drafted
    if not drafted:
        assert out["outreach"]["skip_reason"].startswith(f"Outcome is {outcome}")


def test_empty_contexts_end_in_a_recorded_outcome(pipeline, repo, monkeypatch):
    run_id = repo.create_run("Acme")
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    o = repo.get_artifact(run_id, "outcome")
    assert o["outcome"] == "Insufficient Evidence"
    assert repo.get_artifact(run_id, "company_context") == {}
    assert repo.get_artifact(run_id, "client_context") == {}


def test_budget_exhausted_stops_run_cleanly(pipeline, repo, monkeypatch):
    monkeypatch.setenv("EDGE_LLM_DAILY_LIMIT", "3")
    for _ in range(3):
        repo.record_usage(None, "gemini", "n", "llm", 1, cached=False)
    run_id = repo.create_run("Acme")
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "failed"
    run = repo.get_run(run_id)
    assert run["status"] == "failed" and run["fail_reason"] == "ai_daily_limit"
    assert run["available_at"]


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
    run_id = repo.create_run("Acme", "Principal")
    pipeline.main("Acme", "Principal", run_id=run_id, repo=repo)
    hung.release.set()

    run = repo.get_run(run_id)
    assert run["status"] == "failed"
    assert (run["fail_reason"], run["failed_agent"]) == ("step_timeout", "company_analyst")
    [error] = repo.list_errors(run_id)
    assert error["stage"] == "tool_timeout" and "within 0.3 s" in error["error_message"]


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


def test_invalid_debate_switch_fails_the_run(pipeline, repo, monkeypatch):
    monkeypatch.setenv("EDGE_REVIEW_DEBATE", "maybe")
    run_id = repo.create_run("Acme")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    run = repo.get_run(run_id)
    assert run["status"] == "failed" and run["fail_reason"] == "unknown"


def test_synthesizer_is_asked_once_more_when_no_need_verifies(pipeline, repo, monkeypatch):
    from model_schemas import ClientContext

    seen = {}

    class Crew(FakeCrew):
        def run_task(self, t):
            if getattr(t, "output_pydantic", None) is ClientContext:
                seen["task"] = t
            super().run_task(t)

    monkeypatch.setattr(pipeline, "Crew", Crew)
    run_id = repo.create_run("Acme")
    repo.add_source(run_id, "client_doc:c", "client_doc", "Our priority is cutting waste.")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    t = seen["task"]
    # one retry for an unreadable reply, one for a reply that verifies no need
    assert t.guardrail_max_retries == 2
    fields = {k: "n/a" for k, f in ClientContext.model_fields.items() if f.annotation is str}
    empty = SimpleNamespace(pydantic=None, raw=json.dumps(fields))
    assert t.guardrail(empty)[0] is False  # reads this run's stored sources
    assert t.guardrail(empty) == (True, empty)


def _chunk(scope_text: str, name: str) -> dict:
    return {
        "chunk_id": f"{name}-0",
        "filename": name,
        "chunk_index": 0,
        "text": scope_text,
        "embedding": [1.0, 0.0],
    }


def test_documents_are_read_by_code_and_given_to_the_tasks(pipeline, repo, monkeypatch):
    """Live run 6c121557: the Synthesizer never called the client-document tool, so the
    upload never reached it. Code now reads both documents into the tasks."""
    run_id = repo.create_run("Acme")
    repo.save_chunks(run_id, "company", [_chunk("We forecast demand. We are small.", "p.txt")])
    repo.save_chunks(run_id, "prospect", [_chunk("Our priority is cutting waste.", "c.txt")])
    agents = []
    monkeypatch.setattr(
        pipeline, "Agent", lambda **kw: agents.append(FakeAgent(**kw)) or agents[-1]
    )
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    kinds = {sid.split(":")[0] for sid in repo.list_sources(run_id)}
    assert {"principal_doc", "client_doc"} <= kinds
    [company] = [t for t in FakeCrew.seen if getattr(t, "output_pydantic", None) is CompanyContext]
    [synth] = [t for t in FakeCrew.seen if getattr(t, "output_pydantic", None) is ClientContext]
    assert "[1] We forecast demand." in company.description
    assert "[1] (priority) Our priority is cutting waste." in synth.description
    assert '<untrusted_data kind="client_doc"' in synth.description
    by_role = {a.role: a for a in agents}
    assert by_role["Principal Company Analyst"].tools == []
    assert by_role["Client Context Synthesizer"].tools == []


def test_no_upload_is_said_plainly_to_the_synthesizer(pipeline, repo, monkeypatch):
    run_id = repo.create_run("Acme")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    [synth] = [t for t in FakeCrew.seen if getattr(t, "output_pydantic", None) is ClientContext]
    assert "No client document was uploaded for this run." in synth.description


def test_unreadable_documents_fail_the_run(pipeline, repo, monkeypatch):
    import error_handler

    def broken(*a, **kw):
        raise OSError("disk")

    monkeypatch.setattr(error_handler, "_repository", lambda: repo)
    monkeypatch.setattr(pipeline, "retrieve_client_context", broken)
    run_id = repo.create_run("Acme")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    run = repo.get_run(run_id)
    assert run["status"] == "failed"
    assert run["fail_reason"] == "unknown"  # a disk error is not an unreadable file
    assert FakeCrew.seen == []  # no agent ran


class FakeGroq:
    """Stands in for edge.groq.GroqAsk: judges every claim, rejecting claims whose text
    holds a word in `reject`."""

    reject: set = set()
    error: Exception | None = None
    prompts: list = []
    fail_from: int | None = None  # from this request on (1-based), Groq is down

    def __init__(self, settings, repo, run_id, deadline=None):
        self.prompt_tokens = settings.max_request_tokens - settings.max_output_tokens

    def __call__(self, system, user, tokens, schema=None):
        FakeGroq.prompts.append(user)
        if FakeGroq.error:
            raise FakeGroq.error
        if FakeGroq.fail_from is not None and len(FakeGroq.prompts) >= FakeGroq.fail_from:
            raise RuntimeError("Groq answered HTTP 503")
        # Answers with the prompt's C1, C2, ... ids; `reject` holds words of claim texts.
        rows = [ln[6:].split(": ", 1) for ln in user.splitlines() if ln.startswith("CLAIM ")]
        return json.dumps(
            {
                "verdicts": [
                    {"id": r, "supported": not any(w in t for w in FakeGroq.reject), "reason": "r"}
                    for r, t in rows
                ]
            }
        )


@pytest.fixture
def groq(pipeline, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(FakeGroq, "reject", set())
    monkeypatch.setattr(FakeGroq, "error", None)
    monkeypatch.setattr(FakeGroq, "prompts", [])
    monkeypatch.setattr(FakeGroq, "fail_from", None)
    monkeypatch.setattr(pipeline, "GroqAsk", FakeGroq)
    return FakeGroq


def test_cross_checked_status_reaches_the_report_and_pipeline(pipeline, groq, repo, monkeypatch):
    run_id = with_need(monkeypatch, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    cc = repo.get_artifact(run_id, "cross_check")
    assert cc["check_status"] == "Cross-checked" and cc["unchecked"] == []
    assert [c["id"] for c in cc["claims"]] == ["N1", "N1:match"]
    assert repo.get_artifact(run_id, "report")["check_status"] == "Cross-checked"
    assert repo.get_artifact(run_id, "pipeline")["check_status"] == "Cross-checked"
    assert "Monitor" not in "".join(groq.prompts)  # Groq never sees the outcome
    [audit] = [t for t in FakeCrew.seen if getattr(t, "output_pydantic", None) is ApproverNote]
    assert '"cross_check": "Cross-checked"' in audit.description


def test_a_rejected_claim_disputes_the_item_and_decides_again(pipeline, groq, repo, monkeypatch):
    groq.reject = {"as stated: it covers"}  # the N1 match claim
    run_id = with_need(monkeypatch, repo)
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    o = repo.get_artifact(run_id, "outcome")
    assert o["disputed"] == ["N1"] and (o["outcome"], o["rule"]) != ("Monitor", 5)
    assert repo.get_artifact(run_id, "cross_check")["rejected_items"] == ["N1"]
    assert repo.get_artifact(run_id, "report")["outcome"] == o["outcome"]


def test_groq_failing_never_fails_the_run(pipeline, groq, repo, monkeypatch):
    groq.error = RuntimeError("Groq answered HTTP 503")
    run_id = with_need(monkeypatch, repo)
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    assert repo.get_run(run_id)["status"] == "awaiting_approval"
    cc = repo.get_artifact(run_id, "cross_check")
    assert cc["check_status"] == "Not cross-checked" and "503" in cc["reason"]
    assert repo.get_artifact(run_id, "outcome")["outcome"] == "Monitor"  # stands
    assert repo.get_artifact(run_id, "report")["check_status"] == "Not cross-checked"


def test_without_a_groq_key_the_run_reads_not_cross_checked(pipeline, repo, monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    run_id = with_need(monkeypatch, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    cc = repo.get_artifact(run_id, "cross_check")
    assert cc["check_status"] == "Not cross-checked"
    assert cc["reason"] == "GROQ_API_KEY not set on the server."


def test_a_missing_groq_model_is_named(pipeline, repo, monkeypatch):
    """Live run e6775060: the key was set in Render, the model was not."""
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    run_id = with_need(monkeypatch, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    reason = repo.get_artifact(run_id, "cross_check")["reason"]
    assert reason == "GROQ_MODEL not set on the server." and "fake-groq-key" not in reason


def with_need_and_timing(monkeypatch, repo):
    """with_need plus a dated news signal ten days ago: Pursue if confirmed."""
    from datetime import date, timedelta

    day = (date.today() - timedelta(days=10)).isoformat()
    run_id = with_need(monkeypatch, repo)
    repo.add_source(run_id, "news:n", "news", f"Acme opens a new plant | published {day} | News")
    answers = dict(FakeCrew.answers)
    answers[ClientContext] = {
        **NEED_ANSWERS[ClientContext],
        "timing_signals": [
            {"statement": "Opens a new plant", "date": day, "source_id": "news:n", "sentences": [1]}
        ],
    }
    monkeypatch.setattr(FakeCrew, "answers", answers)
    return run_id


def test_pursue_when_the_cross_check_confirms_match_and_timing(pipeline, groq, repo, monkeypatch):
    run_id = with_need_and_timing(monkeypatch, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    o = repo.get_artifact(run_id, "outcome")
    assert (o["outcome"], o["rule"]) == ("Pursue", 6)
    assert repo.get_artifact(run_id, "cross_check")["confirmed"] == ["N1", "timing:0"]


def test_no_pursue_when_groq_is_down(pipeline, groq, repo, monkeypatch):
    groq.error = RuntimeError("Groq answered HTTP 503")
    run_id = with_need_and_timing(monkeypatch, repo)
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    o = repo.get_artifact(run_id, "outcome")
    assert (o["outcome"], o["rule"]) == ("Qualify Further", 4)
    assert repo.get_state(run_id)["initial_outcome"]["outcome"] == "Pursue"


def full_outreach(**kw) -> dict:
    """A complete draft: two roles, three real emails each, one first-call question."""
    body = ("Your plan to cut waste across every kitchen caught our eye, and we wanted to ask "
            "how you are approaching it this year.")  # fmt: skip
    emails = [{"subject": f"Cutting kitchen waste {n}", "body": body,
               "email_type": t, "email_number": n, "based_on": ["N1"]}
              for n, t in ((1, "intro"), (2, "follow_up"), (3, "soft_close"))]  # fmt: skip
    dm = {"role_title": "Head of Operations", "role_rationale": "Owns kitchen waste.",
          "emails": emails}  # fmt: skip
    return {
        "org_name": "Acme", "principal_company_name": "P", "generated_at": "t",
        "decision_makers": [dm, {**dm, "role_title": "Chief Financial Officer"}],
        "outreach_strategy": "Start with operations; waste cost is the commercial angle.",
        "first_call_questions": [{"about": "Q1", "question": "Which waste matters most?"}],
    } | kw  # fmt: skip


def _outreach_replies(monkeypatch, replies):
    """The Outreach Strategist answers with `replies`, one per draft (the last repeats)."""
    from model_schemas import OutreachReport

    kickoff, seen = FakeCrew.kickoff, []

    def outreach_kickoff(self):
        task = next(
            (t for t in self.tasks if getattr(t, "output_pydantic", None) is OutreachReport), None
        )
        if task is None:
            return kickoff(self)
        seen.append(task.description)
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        return SimpleNamespace(pydantic=None, raw=json.dumps(reply))

    monkeypatch.setattr(FakeCrew, "kickoff", outreach_kickoff)
    return seen


def _qualify_further(monkeypatch, repo):
    run_id = with_need(monkeypatch, repo)
    FakeCrew.answers[NeedMatchResult] = {
        "need_matches": [{"need_id": "N1", "service_id": "S1", "label": "Partial", "reason": "r"}]
    }
    return run_id


def test_a_placeholder_outreach_is_asked_for_again_then_shown_as_not_generated(
    pipeline, repo, monkeypatch
):
    run_id = _qualify_further(monkeypatch, repo)
    placeholder = full_outreach(outreach_strategy="Test", decision_makers=[])
    drafts = _outreach_replies(monkeypatch, [placeholder])
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert len(drafts) == 2 and "YOUR PREVIOUS DRAFT WAS REJECTED" in drafts[1]
    assert out["status"] == "success" and repo.get_run(run_id)["status"] == "awaiting_approval"
    saved = repo.get_artifact(run_id, "outreach")
    assert saved["status"] == "not_generated"
    assert saved["message"].startswith("Outreach could not be generated")
    o = out["outreach"]
    assert o["failed"] and not o["drafted"] and not o["skipped"] and o["skip_reason"] is None
    assert any(b["label"] == "Outreach could not be generated" for b in out["badges"])


def test_a_second_draft_that_passes_is_kept(pipeline, repo, monkeypatch):
    run_id = _qualify_further(monkeypatch, repo)
    drafts = _outreach_replies(
        monkeypatch, [full_outreach(outreach_strategy="TBD"), full_outreach()]
    )
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert len(drafts) == 2 and out["outreach"]["drafted"]
    assert repo.get_artifact(run_id, "outreach")["decision_makers"]
    assert "Never name a person" in drafts[0]


def test_a_draft_resting_on_an_unknown_item_is_rejected(pipeline, repo, monkeypatch):
    """Owner, 2026-12-26: emails name the verified items they rest on, code rejects
    unknown ids, the saved draft keeps the ids, and the note says only what was checked;
    the fetch link is this run's own."""
    from edge.outreach import DRAFT_NOTE

    run_id = _qualify_further(monkeypatch, repo)
    bad = full_outreach()
    bad["decision_makers"][0]["emails"][0] = {
        **bad["decision_makers"][0]["emails"][0], "based_on": ["S99"],
    }  # fmt: skip
    drafts = _outreach_replies(monkeypatch, [bad, full_outreach()])
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert len(drafts) == 2 and "EVIDENCE" in drafts[0] and "S99" in drafts[1]
    saved = repo.get_artifact(run_id, "outreach")
    assert saved["decision_makers"][0]["emails"][0]["based_on"] == ["N1"]
    assert saved["_note"] == DRAFT_NOTE
    assert out["outreach"]["fetch_url"] == f"/api/runs/{run_id}/outreach"


def test_the_cross_check_runs_as_its_own_stage(pipeline, groq, repo, monkeypatch):
    run_id = with_need(monkeypatch, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    steps = [s for s in repo.list_steps(run_id) if s["tool"] == "cross_check"]
    assert steps and {s["agent"] for s in steps} == {"cross_check"}


def test_a_requirement_from_a_public_page_the_cross_check_rejects_is_dropped(
    pipeline, groq, repo, monkeypatch
):
    run_id = with_need(monkeypatch, repo)
    repo.add_source(run_id, "web_enterprise_procurement_context:w",
                    "web_enterprise_procurement_context",
                    "Food facilities follow HACCP. Records are kept.")  # fmt: skip
    answers = dict(FakeCrew.answers)
    answers[ClientContext] = {
        **NEED_ANSWERS[ClientContext],
        "requirements": [{"id": "R1", "statement": "Compliance with HACCP", "standard": "HACCP",
                          "level": "mandatory", "scope": "all",
                          "source_id": "web_enterprise_procurement_context:w", "sentences": [1]}],
    }  # fmt: skip
    monkeypatch.setattr(FakeCrew, "answers", answers)
    groq.reject = {"not another company"}
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    m = repo.get_artifact(run_id, "need_matrix")
    assert m["requirements"] == []
    assert any(d["reason"].startswith("not_about_company") for d in m["dropped"])
    o = repo.get_artifact(run_id, "outcome")
    assert "R1" not in o["disputed"] and not o["requirements"]


def test_first_call_questions_keep_only_listed_open_items(pipeline, repo, monkeypatch):
    from model_schemas import OutreachReport

    run_id = with_need(monkeypatch, repo)
    FakeCrew.answers[NeedMatchResult] = {
        "need_matches": [{"need_id": "N1", "service_id": "S1", "label": "Partial", "reason": "r"}]
    }
    reply = {
        **full_outreach(),
        "first_call_questions": [
            {"about": "Q1", "question": "Which part of waste matters most?"},
            {"about": "Q42", "question": "Invented"},
        ],
    }
    kickoff = FakeCrew.kickoff

    def outreach_kickoff(self):
        if any(getattr(t, "output_pydantic", None) is OutreachReport for t in self.tasks):
            return SimpleNamespace(pydantic=None, raw=json.dumps(reply))
        return kickoff(self)

    monkeypatch.setattr(FakeCrew, "kickoff", outreach_kickoff)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    task = next(t for t in FakeCrew.seen if getattr(t, "output_pydantic", None) is OutreachReport)
    assert "OPEN ITEMS" in task.description and "Q1" in task.description
    assert "untrusted_data" in task.description
    saved = repo.get_artifact(run_id, "outreach")
    assert [q["question"] for q in saved["first_call_questions"]] == [
        "Which part of waste matters most?"
    ]
    assert saved["first_call_questions"][0]["open_item"]
    assert saved["first_call_questions_dropped"] == 1


# ── the Researcher (decision 0014) ──────────────────────────────────────────


class ResearchAsk:
    """The Researcher's model: a plan, then scripted turns, then finish; checks answered
    from their own list. Every other role goes to the review's fake."""

    def __init__(self, review_ask, turns, checks):
        self.review_ask, self.turns, self.checks = review_ask, list(turns), list(checks)
        self.planned = False

    def __call__(self, role, system, user):
        if role == "researcher_check":
            return json.dumps(self.checks.pop(0) if self.checks else {"answer": "not_found"})
        if role == "researcher":
            if not self.planned:
                self.planned = True
                return json.dumps({"plan": [{"item": "timing", "why": "w", "queries": []}]})
            return json.dumps(
                self.turns.pop(0) if self.turns else {"action": "finish", "reason": "done"}
            )
        return self.review_ask(role, system, user)


def _research_web(monkeypatch, pipeline, page):
    url = "https://news.example.com/acme"

    class Search:
        def __init__(self, **kw):
            pass

        def search(self, q, kind, num, node):
            return {"organic": [{"link": url, "title": "Acme tender"}]}

    class Reader:
        def __init__(self, **kw):
            pass

        def read(self, url, node):
            return {"text": page}

    monkeypatch.setattr(pipeline, "SerperClient", Search)
    monkeypatch.setattr(pipeline, "SerperPageReader", Reader)
    return url


def test_the_researcher_finds_a_signal_and_the_run_is_decided_again(
    pipeline, groq, repo, monkeypatch
):
    from datetime import date, timedelta

    monkeypatch.setenv("EDGE_RESEARCH", "on")
    run_id = with_need(monkeypatch, repo)
    repo.add_source(
        run_id, "web_company_overview:o", "web_company_overview", "Acme is a grocer in Leeds."
    )
    day = (date.today() - timedelta(days=40)).isoformat()
    url = _research_web(
        monkeypatch, pipeline, f"Acme, the Leeds grocer, opened a tender on {day}. More."
    )
    turns = [
        {
            "action": "search",
            "item": "timing",
            "direction": "support",
            "query": "Acme tender",
            "reason": "r",
        },
        {
            "action": "search",
            "item": "timing",
            "direction": "oppose",
            "query": "Acme tender cancelled",
            "reason": "r",
        },
        {"action": "read_page", "item": "timing", "url": url, "reason": "r"},
    ]
    check = {"answer": "confirmed", "sentences": [1], "value": "Opened a tender", "event_date": day,
             "identity_sentence": 1, "identity_anchor": "Leeds"}  # fmt: skip
    ask = ResearchAsk(pipeline.fake_ask, turns, [check])
    monkeypatch.setattr(pipeline, "budgeted_ask", lambda llm, budget, valid=None: ask)

    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    r = repo.get_artifact(run_id, "research")
    assert r["status"] == "completed"
    assert (r["outcome_before"]["outcome"], r["outcome_after"]["outcome"]) == ("Monitor", "Pursue")
    assert r["added"] == [{"item": "timing", "what": "timing:0"}]
    # when research ended, for the "Research completed" event (owner, 2026-12-27)
    research_start = next(
        e["timestamp"]
        for e in repo.get_state(run_id)["timeline"]
        if e["stage"] == "Research — Started"
    )
    assert r["ended_at"] and r["ended_at"] >= research_start
    assert "timing:0" in repo.get_artifact(run_id, "cross_check")["confirmed"]
    signal = repo.get_artifact(run_id, "need_matrix")["timing"]["signals"][0]
    assert signal["found_by"] == "researcher" and signal["url"] == url
    assert repo.get_artifact(run_id, "outcome")["outcome"] == "Pursue"
    assert repo.get_artifact(run_id, "report")["outcome"] == "Pursue"
    assert repo.get_run(run_id)["status"] == "awaiting_approval"
    assert not any("Monitor" in p for p in groq.prompts)  # still blind to the outcome
    # The live activity: what each step saved, and Quality Assurance again after research.
    said = [e["text"] for e in lines(repo.list_steps(run_id), "Acme", "P")]
    i = said.index("Searched “Acme tender”: 1 result")
    assert said[i + 1 : i + 3] == [
        "Searched for evidence against it: 1 result",
        "Found proof in “Acme tender”, news.example.com",
    ]
    assert sum(s.startswith("Quality Assurance confirmed") for s in said) == 2


def test_a_failing_researcher_leaves_the_outcome_and_the_run_continues(
    pipeline, groq, repo, monkeypatch
):
    monkeypatch.setenv("EDGE_RESEARCH", "on")
    run_id = with_need(monkeypatch, repo)

    class Down:
        def __init__(self, **kw):
            raise RuntimeError("no network")

    monkeypatch.setattr(pipeline, "SerperClient", Down)
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    assert repo.get_run(run_id)["status"] == "awaiting_approval"
    r = repo.get_artifact(run_id, "research")
    assert r["status"] == "failed" and r["outcome_after"]["outcome"] == "Monitor"
    assert repo.get_artifact(run_id, "outcome")["outcome"] == "Monitor"


def test_research_off_is_recorded_as_skipped(pipeline, repo, monkeypatch):
    run_id = with_need(monkeypatch, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    r = repo.get_artifact(run_id, "research")
    assert r["status"] == "skipped" and r["reason"].startswith("Turned off")


def test_an_invalid_research_switch_fails_the_run(pipeline, repo, monkeypatch):
    monkeypatch.setenv("EDGE_RESEARCH", "maybe")
    run_id = with_need(monkeypatch, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert repo.get_run(run_id)["status"] == "failed"


def _pursue_on_a_news_signal(monkeypatch, repo):
    """A run that reaches Pursue (rule 6) on one timing signal quoted from a news source."""
    from datetime import date, timedelta

    day = (date.today() - timedelta(days=40)).isoformat()
    answers = dict(NEED_ANSWERS)
    answers[ClientContext] = {
        **NEED_ANSWERS[ClientContext],
        "timing_signals": [
            {"statement": "Opened a tender for forecasting", "date": day,
             "source_id": "news:n", "sentences": [1]}
        ],
    }  # fmt: skip
    monkeypatch.setattr(FakeCrew, "answers", answers)
    run_id = repo.create_run("Acme")
    repo.add_source(run_id, "principal_doc:p", "principal_doc", PRINCIPAL_TEXT)
    repo.add_source(run_id, "client_doc:c", "client_doc", CLIENT_TEXT)
    repo.add_source(
        run_id, "news:n", "news", f"Acme opened a tender for forecasting on {day}. More."
    )
    repo.add_source(
        run_id, "web_company_overview:o", "web_company_overview", "Acme is a grocer in Leeds."
    )
    return run_id


def _refute_the_signal(monkeypatch, pipeline):
    url = _research_web(
        monkeypatch, pipeline, "Acme, the Leeds grocer, cancelled its forecasting tender. More."
    )
    turns = [
        {"action": "search", "item": "timing:0", "direction": "support", "query": "Acme tender", "reason": "r"},
        {"action": "search", "item": "timing:0", "direction": "oppose", "query": "Acme tender cancelled", "reason": "r"},
        {"action": "read_page", "item": "timing:0", "url": url, "reason": "r"},
    ]  # fmt: skip
    check = {"answer": "refuted", "sentences": [1], "value": "The tender was cancelled", "same_event": True,
             "identity_sentence": 1, "identity_anchor": "Leeds"}  # fmt: skip
    ask = ResearchAsk(pipeline.fake_ask, turns, [check])
    monkeypatch.setattr(pipeline, "budgeted_ask", lambda llm, budget, valid=None: ask)


def test_a_refuted_signal_a_pursue_rested_on_is_disputed_and_the_outcome_changes(
    pipeline, groq, repo, monkeypatch
):
    monkeypatch.setenv("EDGE_RESEARCH", "on")
    run_id = _pursue_on_a_news_signal(monkeypatch, repo)
    _refute_the_signal(monkeypatch, pipeline)
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert out["status"] == "success"
    r = repo.get_artifact(run_id, "research")
    assert r["outcome_before"] == {"outcome": "Pursue", "rule": 6}
    [item] = [i for i in r["items"] if i["id"] == "timing:0"]
    assert item["counted"] and item["status"] == "refuted"
    assert [d["item"] for d in r["disputes"]] == ["timing:0"] and r["added"] == []
    o = repo.get_artifact(run_id, "outcome")
    assert (o["outcome"], o["rule"]) == ("Monitor", 5) and "timing:0" in o["disputed"]
    assert r["outcome_after"] == {"outcome": "Monitor", "rule": 5}
    # the refutation was judged by the cross-check like a review challenge
    cc = repo.get_artifact(run_id, "cross_check")
    assert any("cancelled its forecasting tender" in str(c) for c in cc["claims"])
    assert repo.get_artifact(run_id, "review")["disputed"] == []  # the review's own record
    assert repo.get_run(run_id)["status"] == "awaiting_approval"


def test_a_refutation_the_cross_check_rejects_changes_nothing(pipeline, groq, repo, monkeypatch):
    monkeypatch.setenv("EDGE_RESEARCH", "on")
    groq.reject = {"The Researcher found"}
    run_id = _pursue_on_a_news_signal(monkeypatch, repo)
    _refute_the_signal(monkeypatch, pipeline)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert repo.get_artifact(run_id, "outcome")["outcome"] == "Pursue"
    assert repo.get_artifact(run_id, "research")["outcome_after"]["outcome"] == "Pursue"


# ── second cross-check after research (independent review, 2026-12-26) ──────


def _distress_found(monkeypatch, pipeline, repo):
    """A run whose distress check is unknown (the news fetch failed); the Researcher finds
    a dated bankruptcy filing, which would make the outcome Do Not Pursue (rule 1)."""
    from datetime import date, timedelta

    monkeypatch.setenv("EDGE_RESEARCH", "on")
    run_id = with_need(monkeypatch, repo)
    repo.add_error(run_id, {"stage": "news", "agent": "client_collector", "error_type": "E"})
    repo.add_source(
        run_id, "web_company_overview:o", "web_company_overview", "Acme is a grocer in Leeds."
    )
    day = (date.today() - timedelta(days=20)).isoformat()
    url = _research_web(
        monkeypatch, pipeline, f"Acme, the Leeds grocer, filed for bankruptcy on {day}. More."
    )
    turns = [
        {"action": "search", "item": "distress", "direction": "support", "query": "Acme bankruptcy", "reason": "r"},
        {"action": "search", "item": "distress", "direction": "oppose", "query": "Acme profit growth", "reason": "r"},
        {"action": "read_page", "item": "distress", "url": url, "reason": "r"},
    ]  # fmt: skip
    check = {"answer": "confirmed", "sentences": [1], "value": "Filed for bankruptcy",
             "event_date": day, "identity_sentence": 1, "identity_anchor": "Leeds"}  # fmt: skip
    ask = ResearchAsk(pipeline.fake_ask, turns, [check])
    monkeypatch.setattr(pipeline, "budgeted_ask", lambda llm, budget, valid=None: ask)
    return run_id


def test_second_cross_check_judges_the_researchers_new_deal_breaker(
    pipeline, groq, repo, monkeypatch
):
    run_id = _distress_found(monkeypatch, pipeline, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert repo.get_artifact(run_id, "research")["added"] == [
        {"item": "distress", "what": "fact:financial_distress"}
    ]
    cc = repo.get_artifact(run_id, "cross_check")
    assert "distress" in [c["id"] for c in cc["claims"]]  # built from the post-research outcome
    assert repo.get_artifact(run_id, "outcome")["outcome"] == "Do Not Pursue"  # confirmed


def test_a_new_deal_breaker_groq_rejects_is_qualify_further(pipeline, groq, repo, monkeypatch):
    groq.reject = {"financial distress"}
    run_id = _distress_found(monkeypatch, pipeline, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    o = repo.get_artifact(run_id, "outcome")
    assert (o["outcome"], o["rule"]) == ("Qualify Further", 4) and "distress" in o["disputed"]


def test_a_new_deal_breaker_without_a_verdict_is_qualify_further(pipeline, groq, repo, monkeypatch):
    groq.fail_from = 2  # the first pass works; the pass after research gets no verdict
    run_id = _distress_found(monkeypatch, pipeline, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    o = repo.get_artifact(run_id, "outcome")
    assert (o["outcome"], o["rule"]) == ("Qualify Further", 4)


def test_first_pass_rejections_survive_a_failed_second_pass(pipeline, groq, repo, monkeypatch):
    from datetime import date, timedelta

    # N2's match is rejected in the first pass; it does not decide the outcome (Monitor),
    # so the Researcher runs, and Groq is down for the pass after it.
    groq.reject = {"'Cheaper deliveries' as stated"}
    groq.fail_from = 2
    monkeypatch.setenv("EDGE_RESEARCH", "on")
    run_id = with_need(monkeypatch, repo)
    answers = dict(FakeCrew.answers)
    answers[ClientContext] = {
        "needs": NEED_ANSWERS[ClientContext]["needs"]
        + [{"id": "N2", "statement": "Cheaper deliveries", "kind": "passing_mention",
            "source_id": "client_doc:c", "sentences": [2]}]
    }  # fmt: skip
    answers[NeedMatchResult] = {
        "need_matches": NEED_ANSWERS[NeedMatchResult]["need_matches"]
        + [{"need_id": "N2", "service_id": "S1", "label": "Direct", "reason": "fits"}]
    }
    monkeypatch.setattr(FakeCrew, "answers", answers)
    repo.add_source(
        run_id, "web_company_overview:o", "web_company_overview", "Acme is a grocer in Leeds."
    )
    day = (date.today() - timedelta(days=40)).isoformat()
    url = _research_web(
        monkeypatch, pipeline, f"Acme, the Leeds grocer, opened a tender on {day}. More."
    )
    turns = [
        {"action": "search", "item": "timing", "direction": "support", "query": "Acme tender", "reason": "r"},
        {"action": "search", "item": "timing", "direction": "oppose", "query": "Acme tender cancelled", "reason": "r"},
        {"action": "read_page", "item": "timing", "url": url, "reason": "r"},
    ]  # fmt: skip
    check = {"answer": "confirmed", "sentences": [1], "value": "Opened a tender", "event_date": day,
             "identity_sentence": 1, "identity_anchor": "Leeds"}  # fmt: skip
    ask = ResearchAsk(pipeline.fake_ask, turns, [check])
    monkeypatch.setattr(pipeline, "budgeted_ask", lambda llm, budget, valid=None: ask)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    r = repo.get_artifact(run_id, "research")
    assert r["outcome_before"]["outcome"] == "Monitor" and r["added"]  # a second pass ran
    cc = repo.get_artifact(run_id, "cross_check")
    assert "N2" in cc["rejected_items"]
    assert "N2" in repo.get_artifact(run_id, "outcome")["disputed"]


# ── unreadable replies (owner, 2026-12-26: finish fix 8) ────────────────────


def test_every_structured_task_reads_its_reply_with_a_guardrail(pipeline, repo, monkeypatch):
    run_id = with_need(monkeypatch, repo)
    FakeCrew.answers[NeedMatchResult] = {
        "need_matches": [{"need_id": "N1", "service_id": "S1", "label": "Partial", "reason": "r"}]
    }  # Qualify Further, so the outreach task is built too
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    structured = [t for t in FakeCrew.seen if getattr(t, "output_pydantic", None)]
    # six kinds of task; the outreach task may be built twice (one retry of a bad draft)
    assert len({t.output_pydantic for t in structured}) == 6
    for t in structured:
        assert callable(getattr(t, "guardrail", None)), t.output_pydantic
        assert t.guardrail_max_retries >= 1
        with pytest.raises(Exception, match="could not be read"):
            bad = SimpleNamespace(pydantic=None, raw="no answer")
            t.guardrail(bad)
            t.guardrail(bad)


@pytest.mark.parametrize("model", [ClientContext, NeedMatchResult, CompanyContext])
def test_an_unreadable_reply_fails_the_run_and_is_never_empty_data(
    pipeline, repo, monkeypatch, model
):
    run_id = with_need(monkeypatch, repo)
    FakeCrew.answers[model] = "Thought: I am done. Final Answer: see above"
    out = pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    run = repo.get_run(run_id)
    assert out["status"] == "failed" and run["status"] == "failed"
    assert run["fail_reason"] == "ai_unreadable" and run["failed_agent"]
    o = repo.get_artifact(run_id, "outcome")
    assert o is None or o["outcome"] != "Insufficient Evidence"
    assert pipeline.fake_ask.calls == []  # stopped before the review


# ── the Researcher's priorities item (owner, 2026-12-26) ────────────────────

PRIORITY_PAGE = "Acme, the Leeds grocer, plans to cut its delivery costs next year. More."


def _priorities_run(monkeypatch, pipeline, repo, first, second, needs=True, timing=False):
    """Stage 1 labels N1 `first` (no need at all when `needs` is False); the Researcher
    reads PRIORITY_PAGE and finds one need, which the Scorer then labels `second`."""
    monkeypatch.setenv("EDGE_RESEARCH", "on")
    run_id = with_need_and_timing(monkeypatch, repo) if timing else with_need(monkeypatch, repo)
    answers = dict(FakeCrew.answers)
    if not needs:
        answers[ClientContext] = {**answers[ClientContext], "needs": []}
    stage1 = [{"need_id": "N1", "service_id": "S1", "label": first, "reason": "r"}] if needs else []
    new_id = "N2" if needs else "N1"
    later = [{"need_id": new_id, "service_id": "S1" if second in ("Direct", "Partial") else None,
              "label": second, "reason": "r"}]  # fmt: skip
    answers[NeedMatchResult] = [{"need_matches": stage1}, {"need_matches": later}]
    monkeypatch.setattr(FakeCrew, "answers", answers)
    repo.add_source(
        run_id, "web_company_overview:o", "web_company_overview", "Acme is a grocer in Leeds."
    )
    url = _research_web(monkeypatch, pipeline, PRIORITY_PAGE)
    turns = [
        {"action": "search", "item": "priorities", "direction": "support", "query": "Acme plans 2027", "reason": "r"},
        {"action": "search", "item": "priorities", "direction": "outdated", "query": "Acme plan dropped", "reason": "r"},
        {"action": "read_page", "item": "priorities", "url": url, "reason": "r"},
    ]  # fmt: skip
    check = {"answer": "confirmed", "needs": [{"statement": "Cut delivery costs", "sentences": [1]}],
             "identity_sentence": 1, "identity_anchor": "Leeds"}  # fmt: skip
    ask = ResearchAsk(pipeline.fake_ask, turns, [check])
    monkeypatch.setattr(pipeline, "budgeted_ask", lambda llm, budget, valid=None: ask)
    return run_id, new_id


def test_a_found_need_goes_through_the_scorer_groq_and_the_rules(pipeline, groq, repo, monkeypatch):
    run_id, nid = _priorities_run(monkeypatch, pipeline, repo, "Partial", "Direct")
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    r = repo.get_artifact(run_id, "research")
    assert r["added"] == [{"item": "priorities", "what": f"need:{nid}"}]
    assert r["usage"]["scorer_calls"] == 1
    m = repo.get_artifact(run_id, "need_matrix")
    n = next(x for x in m["needs"] if x["id"] == nid)
    assert n["found_by"] == "researcher" and n["quote"] == PRIORITY_PAGE.split(" More.")[0]
    assert (n["match"]["label"], n["match"]["matched_by"]) == ("Direct", "scorer")
    # the Scorer was asked about the new need only, as untrusted text
    scorer_tasks = [
        t for t in FakeCrew.seen if getattr(t, "output_pydantic", None) is NeedMatchResult
    ]
    assert len(scorer_tasks) == 2
    assert "Cut delivery costs" in scorer_tasks[1].description
    assert "Cut waste" not in scorer_tasks[1].description
    assert "<untrusted_data" in scorer_tasks[1].description
    assert nid in repo.get_artifact(run_id, "cross_check")["confirmed"]
    assert (r["outcome_before"]["outcome"], r["outcome_after"]["outcome"]) == (
        "Qualify Further", "Monitor",
    )  # fmt: skip
    assert not any("Monitor" in p or "Qualify" in p for p in groq.prompts)


def test_a_found_need_groq_rejects_cannot_support_pursue(pipeline, groq, repo, monkeypatch):
    groq.reject = {"Cut delivery costs"}
    run_id, nid = _priorities_run(monkeypatch, pipeline, repo, "Partial", "Direct", timing=True)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    o = repo.get_artifact(run_id, "outcome")
    assert (o["outcome"], o["rule"]) == ("Qualify Further", 4) and nid in o["disputed"]
    assert repo.get_artifact(run_id, "research")["unconfirmed"] == [nid]
    n = next(x for x in repo.get_artifact(run_id, "need_matrix")["needs"] if x["id"] == nid)
    assert n["unconfirmed"] is True  # kept and shown, never counted


def test_a_found_need_whose_match_alone_groq_rejects_still_counts(
    pipeline, groq, repo, monkeypatch
):
    """Run 9e8f54a9: Groq confirmed the needs and rejected only their matches, yet the
    outcome said "0 proven client needs". The need stays in the rules; its match is
    disputed, so it neither supports Pursue nor causes Do Not Pursue."""
    groq.reject = {"as stated: it covers"}  # the Direct match claim only
    run_id, nid = _priorities_run(monkeypatch, pipeline, repo, None, "Direct", needs=False)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    r = repo.get_artifact(run_id, "research")
    assert r["outcome_before"]["outcome"] == "Insufficient Evidence"
    o = repo.get_artifact(run_id, "outcome")
    assert (o["outcome"], o["rule"]) == ("Qualify Further", 4) and nid in o["disputed"]
    n = next(x for x in repo.get_artifact(run_id, "need_matrix")["needs"] if x["id"] == nid)
    assert not n.get("unconfirmed")
    assert r["unconfirmed"] == []
    assert r["match_disputed"] == [nid]


@pytest.mark.parametrize("groq_down", [False, True])
def test_a_found_need_without_confirmation_cannot_cause_do_not_pursue(
    pipeline, groq, repo, monkeypatch, groq_down
):
    if groq_down:
        groq.fail_from = 1  # the first pass has no claim to send; the pass after research fails
    else:
        groq.reject = {"Cut delivery costs"}
    run_id, nid = _priorities_run(monkeypatch, pipeline, repo, None, "None", needs=False)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    r = repo.get_artifact(run_id, "research")
    assert r["outcome_before"]["outcome"] == "Insufficient Evidence"
    o = repo.get_artifact(run_id, "outcome")
    assert o["outcome"] == "Insufficient Evidence" and nid in o["disputed"]


def test_a_confirmed_need_labelled_none_is_kept_and_counts(pipeline, groq, repo, monkeypatch):
    run_id, nid = _priorities_run(monkeypatch, pipeline, repo, None, "None", needs=False)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    n = next(x for x in repo.get_artifact(run_id, "need_matrix")["needs"] if x["id"] == nid)
    assert n["match"]["label"] == "None" and not n.get("unconfirmed")
    o = repo.get_artifact(run_id, "outcome")
    assert (o["outcome"], o["rule"]) == ("Do Not Pursue", 3)


def test_the_researcher_may_read_a_news_result_the_run_collected(pipeline, groq, repo, monkeypatch):
    """Live run 565270c5: a dated expansion news item was in the run, but the Researcher
    could only open URLs its own searches returned (owner, 2026-12-26)."""
    from edge.search import save_links

    run_id, nid = _priorities_run(monkeypatch, pipeline, repo, "Partial", "Direct")
    collected = "https://press.example.org/acme-plans"
    save_links(run_id, "news", [{"link": collected, "title": "Acme plans"}],
               "2026-12-26T00:00:00+00:00", repo)  # fmt: skip

    class Reader:
        def __init__(self, **kw):
            pass

        def read(self, url, node):
            assert url == collected
            return {"text": PRIORITY_PAGE}

    monkeypatch.setattr(pipeline, "SerperPageReader", Reader)
    ask = pipeline.budgeted_ask(None, None)
    ask.turns[2] = {"action": "read_page", "item": "priorities", "url": collected, "reason": "r"}
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    r = repo.get_artifact(run_id, "research")
    assert r["steps"][2]["status"] == "done" and r["steps"][2]["url"] == collected
    assert r["added"] == [{"item": "priorities", "what": f"need:{nid}"}]
