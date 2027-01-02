"""The writers (decision 0021): every part's checks, the order of services, the time limit,
and that none of it can fail an analysis. Fake services only."""

import json
import logging
import re
from dataclasses import replace
from types import SimpleNamespace

import pytest

from edge import result_view, stop
from edge.writers import PARTS, BadLines, Writers, read, strict_schema, write_all
from tests.test_pipeline_offline import FakeCrew, pipeline, with_need  # noqa: F401
from tests.test_ui_flow import E749_CC, E749_MATRIX, E749_OUTCOME

KEY, KEY_2 = "gsk-first-key-000111", "gsk-second-key-222333"
ARTS = {"need_matrix": E749_MATRIX, "outcome": E749_OUTCOME, "cross_check": E749_CC,
        "report": {"note": 1}}  # fmt: skip


@pytest.fixture
def settings(monkeypatch):
    from config import writer_settings

    monkeypatch.setenv("GROQ_WRITER_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setenv("GROQ_API_KEY", KEY)
    monkeypatch.setenv("GROQ_API_KEY_2", KEY_2)
    return writer_settings()


def view():
    return result_view.build(ARTS, "Jollibee", "Middleby", counts={"news": 20, "web_a": 1})


def good(part: str, data: dict) -> dict:
    """A reply that passes every check, made from the input itself."""
    if part == "headline":
        return {
            "outcome": data["outcome"],
            "headline": "A real opening",
            "why": "One rule is open.",
        }
    if part == "answers":
        return {"answers": [{"key": f["id"], "answer": "Yes", "note": None if f["has_quote"] else
                             "Nothing was stated."} for f in data["facts"]]}  # fmt: skip
    if part == "questions":
        return {"questions": [{"about": f["id"], "question": "What matters most?", "meaning":
                               "It shows the fit.", "outcome": f["outcome"]} for f in data["facts"]]}  # fmt: skip
    if part == "story":
        return {"steps": [{"key": s["id"], "title": "Read the record", "line": "Public pages.",
                           "second_line": "And documents.", "outcome": s["outcome"]}
                          for s in data["steps"]],
                "agents": [{"key": a["id"], "line": "Delivered it."} for a in data["agents"]]}  # fmt: skip
    rows = data["reasons_for"] + data["reasons_against"]
    return {"reasons": [{"id": r["id"], "title": "Fit", "line": "It fits.", "crm_line": "Fits"}
                        for r in rows]}  # fmt: skip


def data_of(user: str) -> dict:
    return json.loads(re.search(r"\{.*\}", user.split("</untrusted_data>")[0], re.S)[0])


class Http:
    """Groq: `answer(part, data, n)` gives a reply (dict or text) or an HTTP status."""

    def __init__(self, answer=lambda part, data, n: good(part, data)):
        self.answer, self.sent = answer, []

    def post(self, url, headers, json, timeout):  # noqa: A002
        data = data_of(json["messages"][1]["content"])
        self.sent.append(SimpleNamespace(body=json, headers=headers, part=data["part"], data=data,
                                         timeout=timeout))  # fmt: skip
        n = sum(s.part == data["part"] for s in self.sent)
        reply = self.answer(data["part"], data, n)
        if isinstance(reply, int):
            return SimpleNamespace(status_code=reply, json=dict)
        text = reply if isinstance(reply, str) else __import__("json").dumps(reply)
        body = {"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                "usage": {"total_tokens": 100}}  # fmt: skip
        return SimpleNamespace(status_code=200, json=lambda: body)


class Gemini:
    def __init__(self, answer=None):
        self.answer, self.calls = answer, []

    def __call__(self, left):
        def ask(node, system, user):
            self.calls.append(node)
            if isinstance(self.answer, Exception):
                raise self.answer
            data = data_of(user)
            return self.answer or json.dumps(good(data["part"], data))

        return ask


def run(repo, settings, http, gemini=None, **kw):
    run_id = repo.create_run("Jollibee", "Middleby")
    w = Writers(settings, repo, run_id, gemini=gemini, http=http, sleep=kw.pop("sleep", None), **kw)
    return run_id, write_all(w, view(), "Jollibee", "Middleby", {"scorer": "Good fit."})


def test_one_small_call_per_part_in_order_and_the_headline_goes_to_the_others(repo, settings):
    http, gemini = Http(), Gemini()
    run_id, out = run(repo, settings, http, gemini)
    assert [s.part for s in http.sent] == list(PARTS) == list(out["parts"])
    assert out["plain"] == [] and gemini.calls == [] and out["outcome"] == "Qualify Further"
    assert [s.data["headline"] for s in http.sent] == [None] + ["A real opening"] * 4
    for s in http.sent:
        assert s.headers["Authorization"] == f"Bearer {KEY_2}"
        assert s.body["model"] == "qwen/qwen3.8-27b" and s.body["reasoning_effort"] == "none"
        assert "include_reasoning" not in s.body  # only gpt-oss takes it
        assert s.body["response_format"]["json_schema"]["strict"] is True
        prompt = sum(len(m["content"]) for m in s.body["messages"]) / 3
        assert prompt + s.body["max_completion_tokens"] < 5000, s.part
    usage = repo.usage_summary(run_id)
    assert usage["groq_writer"]["calls"] == 5 and "groq" not in usage  # apart from the cross-check
    assert usage["groq_writer_tokens"]["units"] == 500


def _first(rows, **change):
    return [{**rows[0], **change}, *rows[1:]]


BAD = [
    ("headline", lambda g: g | {"outcome": "Pursue"}, "saved one"),
    ("headline", lambda g: g | {"why": "It has 9,999 stores."}, "number"),
    ("headline", lambda g: g | {"why": ""}, "unreadable"),
    ("headline", lambda g: g | {"extra": "x"}, "unreadable"),
    ("headline", lambda g: g | {"why": "N1 is open."}, "code name"),
    ("answers", lambda g: {"answers": _first(g["answers"], key="other")}, "ids"),
    ("answers", lambda g: {"answers": g["answers"][1:]}, "ids"),
    ("answers", lambda g: {"answers": _first(g["answers"], note=None)}, "no note"),
    ("answers", lambda g: {"answers": _first(g["answers"], answer="Yes, in 77 places")}, "number"),
    ("questions", lambda g: {"questions": _first(g["questions"], about="Q9")}, "ids"),
    ("questions", lambda g: {"questions": _first(g["questions"], outcome="Pursue")}, "saved one"),
    ("questions", lambda g: {"questions": _first(g["questions"], question="Why 3.5%?")}, "number"),
    ("story", lambda g: g | {"steps": _first(g["steps"], key="invented")}, "ids"),
    ("story", lambda g: g | {"steps": g["steps"][:-1] + [{**g["steps"][-1], "outcome": "Pursue"}]},
     "saved one"),
    ("story", lambda g: g | {"agents": _first(g["agents"], line="Read 812 pages.")}, "number"),
    ("reasons", lambda g: {"reasons": _first(g["reasons"], id="N7:match")}, "ids"),
    ("reasons", lambda g: {"reasons": _first(g["reasons"], crm_line="x" * 81)}, "unreadable"),
    ("reasons", lambda g: {"reasons": _first(g["reasons"], line="Worth 5 million.")}, "number"),
    *[(p, lambda g: "not json", "unreadable") for p in PARTS],
]  # fmt: skip


@pytest.mark.parametrize("part,spoil,why", BAD)
def test_a_reply_that_breaks_a_check_is_asked_for_once_more_then_gemini(
    repo, settings, part, spoil, why
):
    def spoiled(p, data, n):
        return spoil(good(p, data)) if p == part else good(p, data)

    http, gemini = Http(spoiled), Gemini()
    run_id, out = run(repo, settings, http, gemini)
    tries = [s for s in http.sent if s.part == part]
    assert len(tries) == 2 and gemini.calls == [f"writer_{part}"] and out["plain"] == []
    assert why in tries[1].body["messages"][1]["content"]  # the retry says what was wrong
    [error] = repo.list_errors(run_id)
    assert error["resolved"] and why in error["error_message"]
    # Both wrong: that part alone keeps its plain lines.
    bad = json.dumps(spoil(good(part, tries[0].data)))
    _, out = run(repo, settings, Http(spoiled), lambda left: lambda *a: bad)
    assert out["plain"] == [part] and part not in out["parts"] and len(out["parts"]) == 4


def test_a_second_try_that_passes_is_kept(repo, settings):
    http = Http(lambda p, d, n: "no" if n == 1 else good(p, d))
    gemini = Gemini()
    _, out = run(repo, settings, http, gemini)
    assert len(http.sent) == 10 and gemini.calls == [] and out["plain"] == []


@pytest.mark.parametrize("status,asked", [(429, 1), (404, 1), (500, 2)])
def test_a_limit_or_a_missing_model_goes_straight_to_gemini(repo, settings, status, asked):
    http, gemini = Http(lambda p, d, n: status), Gemini()
    _, out = run(repo, replace(settings, rpm=100, tpm=10**6), http, gemini)
    assert [s.part for s in http.sent] == [p for p in PARTS for _ in range(asked)]
    assert len(gemini.calls) == 5 and out["plain"] == []


def test_the_daily_limit_sends_nothing(repo, settings, monkeypatch):
    repo.record_usage(None, "groq_writer", "writer_headline", "llm", 100, False)
    http, gemini = Http(), Gemini()
    _, out = run(repo, replace(settings, rpd=100), http, gemini)
    assert http.sent == [] and len(gemini.calls) == 5 and out["plain"] == []


def test_the_writers_share_one_time_limit_and_a_long_wait_is_not_made(repo, settings):
    now, slept = {"t": 0.0}, []

    def sleep(s):
        slept.append(s)
        now["t"] += s

    # One request a minute: the second would need a 60 s wait.
    http, gemini = Http(), Gemini()
    _, out = run(repo, replace(settings, rpm=1), http, gemini, sleep=sleep,
                 monotonic=lambda: now["t"])  # fmt: skip
    assert len(http.sent) == 1 and slept == [] and len(gemini.calls) == 4

    def slow(p, d, n):
        now["t"] += 50
        return good(p, d)

    now["t"] = 0.0
    http, gemini = Http(slow), Gemini()
    other = replace(settings, model="another")  # nothing of it is cached
    _, out = run(repo, other, http, gemini, sleep=sleep, monotonic=lambda: now["t"])
    # New lines are not asked for after the limit, and no request may run past it.
    assert out["plain"] == ["questions", "story", "reasons"] and gemini.calls == []
    assert all(s.timeout <= 20 for s in http.sent)


def test_all_services_down_gives_plain_lines_only(repo, settings):
    run_id, out = run(repo, settings, Http(lambda *a: 503), Gemini(RuntimeError("down")))
    assert out["parts"] == {} and out["plain"] == list(PARTS)
    assert result_view.with_lines(view(), out)["headline"] == view()["headline"]
    assert repo.list_errors(run_id) and not any(e["resolved"] for e in repo.list_errors(run_id))


def test_a_stop_still_stops_the_writers(repo, settings):
    def stopping(p, d, n):
        repo.request_stop(run_id, "Ana")
        return good(p, d)

    run_id = repo.create_run("Jollibee", "Middleby")
    repo.start_run(run_id)
    http = Http(stopping)
    with pytest.raises(stop.RunStopped):
        write_all(Writers(settings, repo, run_id, http=http), view(), "J", "M", {})
    assert len(http.sent) == 1


def test_a_stop_also_ends_the_wait_for_gemini(repo, settings):
    def asked(left):
        def ask(*a):
            raise stop.RunStopped("r")

        return ask

    with pytest.raises(stop.RunStopped):
        run(repo, settings, Http(lambda *a: 429), asked)


def test_the_same_facts_are_not_paid_for_twice(repo, settings):
    run(repo, settings, Http())
    http = Http()
    run_id, out = run(repo, settings, http)
    assert http.sent == [] and out["plain"] == []
    assert repo.usage_summary(run_id)["groq_writer"]["cache_hits"] == 5


def test_notes_never_make_a_number_right(settings):
    from edge.writers import HeadlineInput

    data = HeadlineInput(part="headline", prospect="A", seller="B", outcome="Pursue",
                         outcome_meaning="m", facts=[{"id": "x", "about": "", "facts": ["12 sites"]}],
                         agent_notes=[{"agent": "scorer", "note": "It has 40 sites."}])  # fmt: skip
    reply = {"outcome": "Pursue", "headline": "h", "why": "It has 12 sites."}
    model = PARTS["headline"].output_model
    assert read(json.dumps(reply), model, data).why == "It has 12 sites."
    with pytest.raises(BadLines, match="number"):
        read(json.dumps(reply | {"why": "It has 40 sites."}), model, data)


@pytest.mark.parametrize("part", PARTS)
def test_strict_schema_requires_every_field_and_allows_no_other(part):
    def walk(s):
        assert set(s) <= {
            "type",
            "properties",
            "required",
            "additionalProperties",
            "items",
            "anyOf",
        }
        if s.get("type") == "object":
            assert s["required"] == list(s["properties"]) and s["additionalProperties"] is False
            for x in s["properties"].values():
                walk(x)
        if "items" in s:
            walk(s["items"])

    walk(strict_schema(PARTS[part].output_model))


# ── settings ──


@pytest.mark.parametrize(
    "second,first,model,key",
    [
        (KEY_2, KEY, "qwen/x", KEY_2),
        ("", KEY, "qwen/x", KEY),
        ("", "", "qwen/x", None),
        (KEY_2, KEY, "", None),
    ],
)
def test_the_key_falls_back_to_the_first_one(monkeypatch, second, first, model, key):
    import config

    monkeypatch.setenv("GROQ_API_KEY_2", second)
    monkeypatch.setenv("GROQ_API_KEY", first)
    monkeypatch.setenv("GROQ_WRITER_MODEL", model)
    monkeypatch.setenv("GROQ_MODEL", "")
    s = config.writer_settings()
    assert (s and s.api_key) == key
    assert config.models_in_use() == ["Google Gemini"] + (["Qwen"] if key else [])


# ── inside an analysis ──


@pytest.fixture
def writing(pipeline, settings, monkeypatch):  # noqa: F811
    """An analysis whose writers call the given fake Groq."""

    def use(http):
        real = Writers
        monkeypatch.setattr(pipeline, "Writers", lambda *a, **kw: real(*a, http=http, **kw))
        return http

    return use


def test_an_analysis_saves_its_lines_and_no_log_holds_a_key(
    pipeline, writing, repo, monkeypatch, caplog  # noqa: F811
):  # fmt: skip
    from model_schemas import ApproverNote

    caplog.set_level(logging.DEBUG)
    http = writing(Http(lambda p, d, n: 401 if p == "story" else good(p, d)))
    run_id = with_need(monkeypatch, repo)
    FakeCrew.answers[ApproverNote] = {"note": "n", "verify_first": [], "context_note": "Solid."}
    assert pipeline.main("Acme", "P", run_id=run_id, repo=repo)["status"] == "success"
    saved = repo.get_artifact(run_id, "result_lines")
    assert saved["outcome"] == "Monitor" and saved["parts"]["headline"]["headline"]
    assert http.sent[0].data["agent_notes"] == [{"agent": "auditor", "note": "Solid."}]
    assert "context_note" not in str(repo.get_artifact(run_id, "report"))
    steps = [e["stage"] for e in repo.get_state(run_id)["timeline"]]
    assert not any("riter" in s for s in steps)  # no stage of its own
    stored = caplog.text + str(repo.list_errors(run_id)) + str(repo.usage_summary(run_id))
    assert KEY not in stored and KEY_2 not in stored


def test_all_five_failing_still_gives_a_finished_analysis(pipeline, writing, repo, monkeypatch):  # noqa: F811
    writing(Http(lambda *a: 503))
    pipeline.fake_ask.replies = {f"writer_{p}": "no json" for p in PARTS}
    run_id = with_need(monkeypatch, repo)
    assert pipeline.main("Acme", "P", run_id=run_id, repo=repo)["status"] == "success"
    assert repo.get_run(run_id)["status"] == "awaiting_approval"
    assert repo.get_artifact(run_id, "result_lines")["plain"] == list(PARTS)


def test_the_fallback_leaves_the_outreach_its_calls(pipeline, writing, repo, monkeypatch):  # noqa: F811
    from tests.test_pipeline_offline import _outreach_replies, _qualify_further, full_outreach

    writing(Http(lambda *a: 429))
    run_id = _qualify_further(monkeypatch, repo)
    _outreach_replies(monkeypatch, [full_outreach()])
    monkeypatch.setenv("EDGE_LLM_DAILY_LIMIT", "6")  # 2 kept in reserve, 4 for the outreach
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert not any(role.startswith("writer_") for role, _ in pipeline.fake_ask.calls)
    assert repo.get_artifact(run_id, "outreach")["decision_makers"]


def test_without_a_writer_model_no_call_is_made(pipeline, repo, monkeypatch):  # noqa: F811
    monkeypatch.delenv("GROQ_WRITER_MODEL", raising=False)
    run_id = with_need(monkeypatch, repo)
    pipeline.main("Acme", "P", run_id=run_id, repo=repo)
    assert repo.get_artifact(run_id, "result_lines") is None
    assert [c[0] for c in pipeline.fake_ask.calls] == ["advocate", "skeptic"]
