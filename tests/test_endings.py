"""How an analysis ends: failed with its real cause, stopped by a person, or finished;
and the AI service's errors that lead there. No outside calls."""

import json
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
import requests
from sqlalchemy import text

from edge import stop
from edge.endings import Restarted, end_failed, end_interrupted
from edge.failures import FAIL_TEXT, FileUnreadable, mark
from edge.llm_budget import BudgetConfig, LlmBudget, UnreadableReply, budgeted_ask, wrap_llm
from edge.tool_limits import ToolTimeout
from tests.fakes import DAILY, PER_MINUTE, ai_error
from tests.test_api import _stage, client  # noqa: F401 (fixture)
from tests.test_pipeline_offline import (  # noqa: F401 (fixtures)
    FakeCrew,
    _qualify_further,
    _research_web,
    groq,
    pipeline,
    with_need,
)

NO_LIMIT = BudgetConfig(daily_limit=500, rpm_limit=0)


def _budget(repo, run_id, **kw):
    waits = []
    return LlmBudget(repo, run_id, NO_LIMIT, sleep=waits.append, **kw), waits


def _usage(repo, run_id):
    with repo.engine.connect() as conn:
        rows = conn.execute(
            text("SELECT * FROM api_usage WHERE run_id = :r ORDER BY id"), {"r": run_id}
        )
        return [dict(r._mapping) for r in rows]


def _agent_call(budget, replies):
    """One task by a real CrewAI agent, built with the settings main.py uses, whose model
    gives `replies` in turn (an exception is raised; the last one repeats)."""
    from crewai import Agent, BaseLLM, Crew, Task

    class Scripted(BaseLLM):
        def call(self, messages, *a, **kw):
            reply = replies.pop(0) if len(replies) > 1 else replies[0]
            if isinstance(reply, BaseException):
                raise reply
            return reply

    model = Scripted(model="m")
    llm = wrap_llm(model, budget, lambda agent: "scorer")
    agent = Agent(role="r", goal="g", backstory="b", llm=llm, max_retry_limit=0)
    task = Task(description="d", expected_output="e", agent=agent)
    return Crew(agents=[agent], tasks=[task]).kickoff().raw


# ── the AI service ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "replies,waits,key",
    [
        ([ai_error(503), "", ai_error(429, PER_MINUTE, "7.2s"), "ok"], [5, 10, 8], None),
        ([ai_error(429, PER_MINUTE, "500s"), "ok"], [60], None),  # never longer than 60 s
        ([ai_error(503)], [5, 10, 20, 40], "ai_busy"),  # exactly 5 tries, whatever CrewAI does
        ([""], [5, 10, 20, 40], "ai_busy"),
        ([ai_error(429, DAILY, "30s")], [], "ai_daily_limit"),  # one try
        # A dropped connection is busy too (the Gemini agents use httpx, embeddings requests).
        ([httpx.ConnectError("x"), httpx.RemoteProtocolError("x"), "ok"], [5, 10], None),
        ([httpx.ReadError("x")], [5, 10, 20, 40], "ai_busy"),
        ([requests.ConnectionError("x")], [5, 10, 20, 40], "ai_busy"),
        # A wrong key or a bad request fails at once.
        ([ai_error(400)], [], "unknown"),
        ([ai_error(403)], [], "unknown"),
        ([httpx.LocalProtocolError("illegal header value")], [], "unknown"),
        ([httpx.UnsupportedProtocol("x")], [], "unknown"),
    ],
)
def test_ai_errors_through_a_real_agent(repo, replies, waits, key):
    run_id = repo.create_run("Acme")
    budget, slept = _budget(repo, run_id)
    if key:
        with pytest.raises(Exception) as e:
            _agent_call(budget, list(replies))
        assert end_failed(repo, run_id, e.value, "stage1", None) == "failed"
    else:
        assert _agent_call(budget, list(replies)) == "ok"
    assert slept == waits
    rows = _usage(repo, run_id)
    assert [r["attempt"] for r in rows] == list(range(1, len(waits) + 2))
    assert [r["wait_seconds"] for r in rows] == [*waits, None]
    assert rows[-1]["status"] == ("failed" if key else "ok")
    assert all(r["model"] == "m" and r["started_at"] for r in rows)

    [error] = repo.list_errors(run_id)  # one problem, one row, however many tries
    assert error["agent"] == "scorer" and bool(error["resolved"]) is (key is None)
    assert rows[0]["error_id"] == error["error_id"]
    texts = [s["detail"] for s in repo.list_steps(run_id) if s["tool"] == "ai_service"]
    expected = [f"The AI service is busy. Trying again in {w} s" for w in waits]
    assert texts == expected + ([] if key else ["The AI service is answering again."])
    run = repo.get_run(run_id)
    assert run["fail_reason"] == key
    if key:
        assert (run["failed_agent"], run["error_id"]) == ("scorer", error["error_id"])
    assert bool(run["available_at"]) is (key == "ai_daily_limit")


def test_googles_daily_limit_refuses_new_starts_until_it_resets(client, repo):  # noqa: F811
    from datetime import timedelta

    run_id = repo.create_run("Acme")
    budget, _ = _budget(repo, run_id)
    with pytest.raises(Exception) as e:
        budget.call("scorer", "m", "p", "", lambda: (_ for _ in ()).throw(ai_error(429, DAILY)))
    end_failed(repo, run_id, e.value, "stage1")
    r = client.post("/api/run", json={"org_name": "B", "upload_ids": [_stage(client)]})
    assert r.status_code == 429  # though our own count is far below the limit
    later = budget.window()[1] + timedelta(minutes=1)
    assert LlmBudget(repo, None, NO_LIMIT, clock=lambda: later).start_refusal() is None


# ── failed: each reason once ────────────────────────────────────────────────


def _marked(key):
    exc = RuntimeError("technical text")
    mark(exc, key=key, agent="skeptic")
    return exc


CAUSES = {
    "ai_busy": lambda: _marked("ai_busy"),
    "ai_daily_limit": lambda: _marked("ai_daily_limit"),
    "ai_unreadable": lambda: UnreadableReply("technical text"),
    "step_timeout": lambda: ToolTimeout("technical text"),
    "review_failed": lambda: _marked("review_failed"),
    "file_unreadable": lambda: FileUnreadable("technical text"),
    "restarted": lambda: Restarted("technical text"),
    "unknown": lambda: KeyError("technical text"),  # nobody planned for this one
}


def test_every_reason_is_covered():
    assert set(CAUSES) == set(FAIL_TEXT)


@pytest.mark.parametrize("key", CAUSES)
def test_a_failed_run_says_why(client, repo, key):  # noqa: F811
    run_id = repo.create_run("Acme")
    try:
        raise RuntimeError("a wrapper") from CAUSES[key]()
    except RuntimeError as e:
        end_failed(repo, run_id, e, "stage1", "scorer")
    repo.set_public_sample(run_id, True)
    [error] = repo.list_errors(run_id)
    failure = client.get(f"/api/runs/{run_id}").get_json()["failure"]
    assert (failure["key"], failure["text"]) == (key, FAIL_TEXT[key])
    assert failure["error_id"] == error["error_id"]
    assert repo.get_run(run_id)["error_message"] == FAIL_TEXT[key]
    assert client.get(f"/api/runs/{run_id}/progress").get_json()["failure"]["key"] == key
    visitor = client.application.test_client().get(f"/api/runs/{run_id}")
    assert visitor.get_json()["failure"]["error_id"] is None
    assert "technical text" not in visitor.text


def test_an_old_failed_run_never_shows_its_technical_text(client, repo):  # noqa: F811
    run_id = repo.create_run("Acme")
    repo.update_run(run_id, status="failed", error_message="KeyError: 'x' in null")
    for path in ("", "/progress"):
        failure = client.get(f"/api/runs/{run_id}{path}").get_json()["failure"]
        assert failure["text"] == FAIL_TEXT["unknown"] and failure["key"] is None
    [line] = client.get(f"/api/runs/{run_id}/progress").get_json()["events"]
    assert line["text"] == "The analysis stopped here" and line["agent"] is None


def test_an_error_nobody_planned_for_answers_plainly(client, repo, monkeypatch):  # noqa: F811
    import api

    def broken(*a, **kw):
        raise KeyError("secret detail")

    monkeypatch.setattr(api, "_run_rows", broken)
    monkeypatch.setitem(api.app.config, "TESTING", False)
    owner = client.get("/api/runs")
    assert owner.status_code == 500 and "secret detail" not in owner.text
    [row] = [e for e in repo.list_errors(None) if e["error_id"] == owner.get_json()["error_id"]]
    assert row["error_type"] == "KeyError"
    visitor = client.application.test_client().get("/api/runs")
    assert visitor.status_code == 500 and "error_id" not in visitor.get_json()
    monkeypatch.setattr(repo, "add_error", broken)  # the row could not be saved
    assert "error_id" not in client.get("/api/runs").get_json()


def test_an_error_on_a_runs_page_names_the_run_to_a_signed_in_person(client, repo, monkeypatch):  # noqa: F811
    import api

    def broken(*a, **kw):
        raise KeyError("secret detail")

    repo.set_public_sample(run_id := repo.create_run("Acme"), True)
    monkeypatch.setattr(api, "_run_payload", broken)
    monkeypatch.setitem(api.app.config, "TESTING", False)
    owner = client.get(f"/api/runs/{run_id}")
    assert owner.status_code == 500
    [row] = repo.list_errors(run_id)
    assert (owner.get_json()["run_id"], owner.get_json()["error_id"]) == (run_id, row["error_id"])
    visitor = client.application.test_client().get(f"/api/runs/{run_id}")
    assert visitor.status_code == 500 and not {"run_id", "error_id"} & set(visitor.get_json())
    missing = client.get("/api/runs/no-such-run").get_json()
    assert missing["error_id"] is not None and "run_id" not in missing


@pytest.mark.parametrize("error,key", [((429, DAILY), "ai_daily_limit"), ((503,), "ai_busy")])
def test_the_ai_being_down_in_the_review_is_named_as_that(
    pipeline,  # noqa: F811
    repo,
    monkeypatch,
    error,
    key,
):
    def down(messages):
        raise ai_error(*error)

    monkeypatch.setattr(pipeline, "LLM", lambda **kw: SimpleNamespace(model="m", call=down))
    monkeypatch.setattr(pipeline, "budgeted_ask", budgeted_ask)
    monkeypatch.setattr(stop, "wait", lambda *a: None)
    run_id = with_need(monkeypatch, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    run = repo.get_run(run_id)
    assert (run["status"], run["fail_reason"], run["failed_agent"]) == ("failed", key, "advocate")
    [row] = repo.list_errors(run_id)
    assert row["error_id"] == run["error_id"] and not row["resolved"]


def test_a_daily_limit_during_the_drafts_finishes_without_them(pipeline, repo, monkeypatch):  # noqa: F811
    from model_schemas import OutreachReport

    run_id, asked, kickoff = _qualify_further(monkeypatch, repo), [], FakeCrew.kickoff

    def outreach(self):
        if any(getattr(t, "output_pydantic", None) is OutreachReport for t in self.tasks):
            asked.append(1)
            exc = ai_error(429, DAILY)
            mark(exc, key="ai_daily_limit", agent="outreach_strategist")
            raise exc
        return kickoff(self)

    monkeypatch.setattr(FakeCrew, "kickoff", outreach)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert repo.get_run(run_id)["status"] == "awaiting_approval" and len(asked) == 1
    assert repo.get_artifact(run_id, "outreach")["decision_makers"] == []
    [row] = repo.list_errors(run_id)
    assert not row["resolved"]


def test_what_arrives_after_the_end_changes_nothing(repo):
    run_id = repo.create_run("Acme")
    live = repo.live(run_id)
    end_failed(repo, run_id, KeyError("x"), "stage1")
    before = repo.get_run(run_id)
    live.add_step(run_id, "scorer", "need_matrix", "late", "milestone")
    live.save_artifact(run_id, "outcome", {"outcome": "Pursue"})
    live.set_state(run_id, {"current_agent": "late"})
    assert repo.end_run(run_id, "awaiting_approval") is None
    assert end_failed(repo, run_id, Restarted("x"), "restart") is None
    assert repo.request_stop(run_id, "Ana") is None
    assert repo.get_run(run_id) == before and repo.list_steps(run_id) == []
    assert repo.get_artifact(run_id, "outcome") is None


# ── stopped ─────────────────────────────────────────────────────────────────


def test_a_stop_ends_a_wait_at_once(repo):
    run_id = repo.create_run("Acme")
    budget = LlmBudget(repo, run_id, NO_LIMIT)  # the real wait

    def press():
        repo.request_stop(run_id, "Ana")
        stop.signal(run_id)

    timer = threading.Timer(0.3, press)
    timer.start()
    began = time.monotonic()
    with pytest.raises(stop.RunStopped):
        _agent_call(budget, [ai_error(429, PER_MINUTE, "50s")])
    timer.join()
    stop.clear(run_id)
    assert time.monotonic() - began < 20  # not the 50 s Google asked for


def _stop_now(repo, run_id):
    """What the budget does before each call once someone has pressed Stop."""
    repo.request_stop(run_id, "Ana")
    stop.check(repo, run_id)


@pytest.mark.parametrize("where", ["advocate", "cross_check", "researcher", "drafts", "the end"])
def test_a_stop_gets_through_every_handler(
    pipeline,  # noqa: F811
    groq,  # noqa: F811
    client,  # noqa: F811
    repo,
    monkeypatch,
    db_url,
    where,
):
    import api
    from edge import graph
    from model_schemas import OutreachReport

    monkeypatch.setenv("EDGE_RESEARCH", "on")
    run_id, reached = _qualify_further(monkeypatch, repo), []
    _research_web(monkeypatch, pipeline, "")
    review, kickoff, build = (
        pipeline.fake_ask,
        FakeCrew.kickoff,
        pipeline._build_pipeline_output,
    )

    def here(place):
        if place == where:
            reached.append(place)
            _stop_now(repo, run_id)

    def ask(role, system, user):
        here(role)
        if role.startswith("researcher"):
            return json.dumps({"plan": [], "action": "finish", "reason": "done"})
        return review(role, system, user)

    def crew(self):
        if any(getattr(t, "output_pydantic", None) is OutreachReport for t in self.tasks):
            here("drafts")
        return kickoff(self)

    def groq_ask(self, *a, **kw):
        here("cross_check")
        return groq_call(self, *a, **kw)

    def built(*a, **kw):
        if where == "the end":  # pressed after the last check
            reached.append(where)
            repo.request_stop(run_id, "Ana")
        return build(*a, **kw)

    groq_call = groq.__call__
    monkeypatch.setattr(groq, "__call__", groq_ask)
    monkeypatch.setattr(pipeline, "budgeted_ask", lambda llm, budget, valid=None: ask)
    monkeypatch.setattr(FakeCrew, "kickoff", crew)
    monkeypatch.setattr(pipeline, "_build_pipeline_output", built)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)

    assert reached == [where]
    assert repo.get_run(run_id)["status"] == "stopped" and repo.active_run() is None
    [entry] = [e for e in repo.list_audit(run_id) if e["event"] == "stopped"]
    assert entry["actor"] == "Ana" and entry["detail"]["requested_at"]
    assert not [e for e in repo.list_errors(run_id) if "Stopped" in e["error_type"]]
    for path in ("", "/progress"):
        r = client.get(f"/api/runs/{run_id}{path}")
        assert r.status_code == 200 and r.get_json()["status"] == "stopped"
        assert r.get_json()["stopping"] is False and "Qualify Further" not in r.text
    assert client.get(f"/api/runs/{run_id}/outreach").status_code == 404
    flow = graph.Workflow(repo, graph.make_checkpointer(db_url), analyse=None, push_crm=None)
    monkeypatch.setattr(api, "_workflow", lambda: flow)
    decision = {"actor": "Ana", "reason": "r"}
    assert client.post(f"/api/runs/{run_id}/approve", json=decision).status_code == 409
    graph.reset_checkpointers()


def test_a_stop_passes_through_the_workflow(repo, db_url):
    from edge import graph

    def analyse(org, principal, run_id, repo):
        _stop_now(repo, run_id)

    run_id = repo.create_run("Acme")
    flow = graph.Workflow(repo, graph.make_checkpointer(db_url), analyse=analyse, push_crm=None)
    flow.start(run_id, "Acme", "P")
    graph.reset_checkpointers()
    assert repo.get_run(run_id)["status"] == "stopped"


def test_a_restart_fails_a_run_or_finishes_stopping_it(repo):
    stopping, working, done = (repo.create_run(n) for n in "ABC")
    repo.end_run(done, "awaiting_approval")
    repo.request_stop(stopping, "Ana")
    assert end_interrupted(repo) == 2
    runs = [repo.get_run(r) for r in (stopping, working, done)]
    assert [(r["status"], r["fail_reason"]) for r in runs] == [
        ("stopped", None), ("failed", "restarted"), ("awaiting_approval", None),
    ]  # fmt: skip


def test_the_stop_button_answers(client, repo):  # noqa: F811
    run_id = repo.create_run("Acme")

    def press(rid=run_id, who="Ana"):
        return client.post(f"/api/runs/{rid}/stop", json={"actor": who})

    assert press(who=" ").status_code == 400
    assert press("0" * 32).status_code == 404
    visitor = client.application.test_client().post(f"/api/runs/{run_id}/stop", json={"actor": "x"})
    assert visitor.status_code == 401
    first, second = press(), press(who="Ben")
    assert first.status_code == 200 and first.get_json() == second.get_json()
    assert repo.get_run(run_id)["stopped_by"] == "Ana"
    assert client.get(f"/api/runs/{run_id}").get_json()["stopping"] is True
    # Nothing new starts until the old analysis has really ended.
    body = {"org_name": "B", "upload_ids": [_stage(client)]}
    assert client.post("/api/run", json=body).status_code == 409
    repo.end_run(run_id, "stopped")
    assert client.post("/api/run", json=body).status_code == 200
    finished = repo.create_run("C")
    repo.end_run(finished, "awaiting_approval")
    assert press(finished).status_code == 409
    stop.clear(run_id)


# ── what is saved ───────────────────────────────────────────────────────────


def test_no_key_prompt_or_page_text_in_the_new_fields(repo):
    from edge.search import SerperClient, SerperPageReader

    class Http:
        def post(self, url, headers, json, timeout):
            body = {
                "organic": [{"title": "T", "link": "https://a.example", "snippet": "SECRET PAGE"}],
                "text": "SECRET PAGE",
                "metadata": {"title": "Page"},
            }
            return SimpleNamespace(
                status_code=200, raise_for_status=lambda: None, json=lambda: body
            )

    run_id = repo.create_run("Acme")
    kw = dict(api_key="SECRET KEY", http=Http(), repo=repo, run_id=run_id)
    SerperClient(**kw).search("Acme news")
    SerperClient(**kw).search("Acme news")  # from the cache
    SerperPageReader(**kw).read("https://a.example")
    budget, _ = _budget(repo, run_id)
    replies = [ai_error(503), "SECRET REPLY"]
    ask = lambda: (_ for _ in ()).throw(r) if isinstance(r := replies.pop(0), Exception) else r  # noqa: E731
    budget.call("scorer", "m", "SECRET PROMPT", "SECRET DOCUMENT", ask)
    rows = _usage(repo, run_id)
    assert [r["status"] for r in rows] == ["ok", "cached", "ok", "failed", "ok"]
    assert json.loads(rows[0]["detail_json"])["results"][0]["link"] == "https://a.example"
    messages = [e["error_message"] for e in repo.list_errors(run_id)]
    steps = [s["detail"] for s in repo.list_steps(run_id)]
    assert "SECRET" not in json.dumps([rows, messages, steps, repo.get_run(run_id)], default=str)


def test_evidence_strength_is_unknown_when_no_claim_was_judged():
    from edge.public_view import evidence_strength

    claims = [{"id": f"N{i}", "kind": "need"} for i in range(1, 6)]
    cc = {
        "check_status": "Not cross-checked",
        "claims": claims,
        "unchecked": [c["id"] for c in claims],
        "verdicts": [],
        "confirmed": [],
        "rejected": [],
    }
    got = evidence_strength(cc, {"needs": [{"id": "N1"}]})
    assert got["percent"] is None and got["band"] is None
