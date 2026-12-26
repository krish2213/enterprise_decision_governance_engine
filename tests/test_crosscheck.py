"""The Groq cross-check (decision 0012, E3). Fake `ask` and fake HTTP only: no network."""

import json
from types import SimpleNamespace

import pytest

from edge.crosscheck import (
    CHECKED,
    NOT_CHECKED,
    PARTLY,
    SYSTEM,
    build_claims,
    cross_check,
    estimate_tokens,
    user_prompt,
)
from edge.outcome import decide

CLIENT = "Intro line. We need partners serving 5,000 sites. Budget is fixed. End."
PRINCIPAL = "We serve over 4,000 sites. We bake bread."
NEWS = "Acme opens 50 stores | published 2026-12-19 | Example News"
SOURCES = {"client_doc:c": CLIENT, "principal_doc:p": PRINCIPAL, "news:n": NEWS}


def matrix():
    return {
        "services": [
            {
                "id": "S1",
                "statement": "Serves 4,000 sites",
                "source_id": "principal_doc:p",
                "quote_parts": ["We serve over 4,000 sites."],
            }
        ],
        "needs": [
            {
                "id": "N1",
                "statement": "Partners for 5,000 sites",
                "kind": "stated_priority",
                "source_id": "client_doc:c",
                "quote_parts": ["We need partners serving 5,000 sites."],
                "match": {
                    "label": "Direct",
                    "reason": "fits",
                    "service_id": "S1",
                    "service_quote_parts": ["We serve over 4,000 sites."],
                },
            },
            {
                "id": "N2",
                "statement": "A fixed budget",
                "kind": "passing_mention",
                "source_id": "client_doc:c",
                "quote_parts": ["Budget is fixed."],
                "match": {"label": "None", "reason": "no service", "service_id": None},
            },
        ],
        "facts": [],
        "timing": {
            "window_months": 6,
            "signals": [
                {
                    "statement": "Opens 50 stores",
                    "date": "2026-12-19",
                    "within_window": True,
                    "source_id": "news:n",
                    "quote_parts": [NEWS],
                },
                {"statement": "Old", "date": "2020-01-01", "within_window": False},
            ],
        },
    }


def outcome(disputed=()):
    return decide(matrix(), {"client_doc", "news"}, set(), set(disputed))


REVIEW = {
    "disputed": ["N2"],
    "accepted": [
        {
            "role": "advocate",
            "item": "N2",
            "reason": "Bread meets the budget need",
            "source_id": "principal_doc:p",
            "quote_parts": ["We bake bread."],
        }
    ],
}


def _claim_ids() -> dict[str, str]:
    """Claim text -> internal id, for every claim these tests can produce."""
    out = {}
    for review in (None, REVIEW):
        for c in build_claims(matrix(), outcome(), review, SOURCES):
            out[c.claim] = c.id
    return out


class FakeAsk:
    """Answers like the real model: with the prompt's C1, C2, ... ids. `reject` and
    `fail_ids` name internal claim ids, which the prompt never shows."""

    def __init__(self, reject=(), fail_on=None, reply=None, fail_ids=()):
        self.reject, self.fail_on, self.reply = set(reject), fail_on, reply
        self.fail_ids = set(fail_ids)  # any batch holding one of these claims fails
        self.prompts = []
        self.ids = _claim_ids()

    def batch(self, user):
        """[(prompt ref, internal id)] for the claims in one prompt."""
        out = []
        for line in user.splitlines():
            if line.startswith("CLAIM "):
                ref_, text = line[6:].split(": ", 1)
                out.append((ref_, self.ids[text]))
        return out

    def __call__(self, system, user, tokens, schema=None):
        self.prompts.append((system, user, tokens))
        if self.fail_on is not None and len(self.prompts) - 1 in self.fail_on:
            raise RuntimeError("503 Service Unavailable")
        batch = self.batch(user)
        if any(i in self.fail_ids for _, i in batch):
            raise RuntimeError("Groq's reply was cut off (finish reason: length)")
        if self.reply is not None:
            return self.reply
        return json.dumps(
            {
                "verdicts": [
                    {"id": r, "supported": i not in self.reject, "reason": "r"} for r, i in batch
                ]
            }
        )


class DictCache:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def put(self, key, verdict):
        self.data[key] = {"supported": verdict.supported, "reason": verdict.reason}


def run(ask, review=REVIEW, prompt_tokens=3500, cache=None, model="m"):
    disputed = (review or {}).get("disputed") or []
    return cross_check(
        matrix(),
        outcome(disputed),
        review,
        SOURCES,
        model=model,
        ask=ask,
        prompt_tokens=prompt_tokens,
        cache=cache,
    )


def test_claims_cover_needs_matches_size_timing_in_window_and_challenges():
    claims = build_claims(matrix(), outcome(), REVIEW, SOURCES)
    ids = [c.id for c in claims]
    # N2 is None: its need is checked, there is no match to check. The old signal is
    # outside the window. Size has no figure here, so it is not a claim.
    assert ids == ["N1", "N1:match", "N2", "timing:0", "challenge:0"]
    match = claims[1]
    assert [e.source_id for e in match.evidence] == ["client_doc:c", "principal_doc:p"]
    assert claims[-1].item == "N2" and claims[-1].kind == "challenge"


def test_evidence_shows_the_quote_with_one_sentence_either_side():
    need = build_claims(matrix(), outcome(), None, SOURCES)[0]
    ctx = need.evidence[0].context
    assert ctx == "Intro line. We need partners serving 5,000 sites. Budget is fixed."


def test_the_second_model_never_sees_the_outcome_and_evidence_is_wrapped():
    ask = FakeAsk()
    run(ask)
    o = outcome()
    for system, user, _ in ask.prompts:
        text = system + user
        assert o["outcome"] not in text and o["rule_text"] not in text
        assert "rule" not in user.lower()
        assert user.count("<untrusted_data") >= 1
        assert "<untrusted_data kind=" not in system


def test_all_supported_is_cross_checked_and_keeps_review_disputes():
    r = run(FakeAsk())
    assert r.check_status == CHECKED and r.unchecked == []
    assert r.rejected_items == [] and r.disputed == ["N2"]


def test_a_rejected_match_disputes_its_need():
    r = run(FakeAsk(reject={"N1:match"}))
    assert r.rejected_items == ["N1"]
    assert r.disputed == ["N1", "N2"]
    # Decided again: N1 was the only Direct stated priority, so Pursue is out of reach.
    assert decide(matrix(), {"client_doc", "news"}, set(), set(r.disputed))["rule"] == 4


def test_a_rejected_challenge_no_longer_disputes_its_item():
    r = run(FakeAsk(reject={"challenge:0"}))
    assert r.dropped_challenges == ["challenge:0"] and r.disputed == []


def test_groq_failing_leaves_the_outcome_and_says_not_cross_checked():
    ask = FakeAsk(fail_on=set(range(100)))
    r = run(ask)
    assert r.check_status == NOT_CHECKED
    assert "503" in r.reason and "Traceback" not in r.reason
    assert r.disputed == ["N2"] and len(r.unchecked) == 5
    assert r.requests == len(ask.prompts) >= 2  # the first try and one retry


def test_a_failed_batch_is_retried_once_in_smaller_batches():
    ask = FakeAsk(fail_on={0})
    r = run(ask)
    assert r.check_status == CHECKED and "recovered on retry" in r.reason
    assert r.failures and r.failures[0].startswith("first try [N1, N1:match")
    assert len(ask.prompts) >= 2


def test_an_unreadable_reply_is_not_a_pass():
    r = run(FakeAsk(reply="All claims look fine."))
    assert r.check_status == NOT_CHECKED and r.verdicts == []


def test_every_failure_is_named_with_its_claims_and_cause():
    """Live run 9ec1f60a showed only the first of several causes."""
    ask = FakeAsk(fail_ids={"timing:0"})
    r = run(ask, prompt_tokens=estimate_tokens(SYSTEM) + 250)
    assert r.check_status == PARTLY and r.unchecked == ["timing:0"]
    assert r.reason.startswith("4 of 5 claim(s) judged; the rest not checked.")
    assert [f.split(" [")[0] for f in r.failures] == ["first try", "retry"]
    assert all("timing:0" in f and "cut off" in f for f in r.failures)
    assert all(f in r.reason for f in r.failures)


def test_every_request_stays_within_the_prompt_budget():
    budget = estimate_tokens(SYSTEM) + 400
    ask = FakeAsk()
    run(ask, prompt_tokens=budget)
    assert len(ask.prompts) >= 2
    for system, user, tokens in ask.prompts:
        assert tokens == estimate_tokens(system + user) <= budget


def test_verdicts_are_cached_by_claim_and_model():
    cache = DictCache()
    run(FakeAsk(reject={"N1:match"}), cache=cache)
    again = FakeAsk()
    r = run(again, cache=cache)
    assert again.prompts == []
    assert r.check_status == CHECKED and all(v.cached for v in r.verdicts)
    assert r.rejected_items == ["N1"]
    other = FakeAsk()
    run(other, cache=cache, model="another-model")
    assert other.prompts  # a different model is asked again


def test_without_a_second_model_nothing_is_called():
    r = cross_check(
        matrix(),
        outcome(),
        None,
        SOURCES,
        model=None,
        ask=None,
        prompt_tokens=0,
        unavailable="GROQ_API_KEY or GROQ_MODEL is not set.",
    )
    assert r.check_status == NOT_CHECKED and "GROQ_API_KEY" in r.reason


def test_prompt_asks_for_one_verdict_per_claim():
    claims = build_claims(matrix(), outcome(), None, SOURCES)
    text = user_prompt(claims[:2])
    assert "CLAIM C1:" in text and "CLAIM C2:" in text and '"verdicts"' in text


# ── the Groq client ─────────────────────────────────────────────────────────


def settings(**kw):
    from config import GroqSettings

    base = dict(
        api_key="fake-key",
        model="openai/gpt-oss-120b",
        rpm=10,
        rpd=100,
        tpm=8000,
        tpd=200000,
        max_request_tokens=5000,
        max_output_tokens=1500,
        reasoning_effort="low",
        timeout_seconds=60,
    )
    return GroqSettings(**(base | kw))


class FakeHttp:
    def __init__(self, status=200, content='{"verdicts": []}', tokens=900, finish="stop"):
        self.status, self.content, self.tokens, self.finish = status, content, tokens, finish
        self.calls = []

    def post(self, url, headers, json, timeout):
        self.calls.append(json)
        body = {
            "choices": [{"message": {"content": self.content}, "finish_reason": self.finish}],
            "usage": {"total_tokens": self.tokens},
        }
        return SimpleNamespace(status_code=self.status, json=lambda: body, text="secret echo")


class Clock:
    def __init__(self):
        self.t, self.slept = 0.0, []

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def groq(repo, http, clock=None, **kw):
    from edge.groq import GroqAsk

    clock = clock or Clock()
    return GroqAsk(
        settings(**kw),
        repo,
        repo.create_run("Acme"),
        http=http,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )


def test_groq_call_sends_limits_and_records_requests_and_tokens(repo):
    http = FakeHttp()
    ask = groq(repo, http)
    assert ask.prompt_tokens == 3500
    assert ask("sys", "user", 1000) == '{"verdicts": []}'
    sent = http.calls[0]
    assert sent["model"] == "openai/gpt-oss-120b" and sent["max_completion_tokens"] == 1500
    assert sent["reasoning_effort"] == "low"
    usage = repo.usage_summary(ask.run_id)
    assert usage["groq"]["by_node"] == {"cross_check": 1}
    assert usage["groq_tokens"]["units"] == 900


def test_groq_call_sends_the_strict_reply_schema_without_reasoning_text(repo):
    from edge.crosscheck import reply_schema

    http = FakeHttp()
    groq(repo, http)("sys", "user", 1000, reply_schema(2))
    sent = http.calls[0]
    assert sent["include_reasoning"] is False
    fmt = sent["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    row = fmt["json_schema"]["schema"]["properties"]["verdicts"]["items"]
    assert row["properties"]["id"]["enum"] == ["C1", "C2"]
    assert set(row["required"]) == {"id", "supported", "reason"}
    assert row["additionalProperties"] is False
    groq(repo, http)("sys", "user", 1000)
    assert http.calls[1]["response_format"] == {"type": "json_object"}


def test_groq_spaces_requests_to_the_token_minute_limit(repo):
    clock = Clock()
    # The first request really used 4,500 tokens (Groq's count replaces the reservation).
    ask = groq(repo, FakeHttp(tokens=4500), clock)
    ask("s", "u", 3000)  # 4,500 with room for the reply
    ask("s", "u", 3000)  # another 4,500 would pass 8,000 in the minute: wait
    assert clock.slept and clock.slept[0] >= 60


def test_groq_spaces_requests_to_the_request_minute_limit(repo):
    clock = Clock()
    ask = groq(repo, FakeHttp(), clock, rpm=2, tpm=100000, max_request_tokens=5000)
    for _ in range(3):
        ask("s", "u", 10)
    assert len(clock.slept) == 1


def test_groq_refuses_a_request_over_the_ceiling_without_calling(repo):
    from edge.groq import GroqUnavailable

    http = FakeHttp()
    with pytest.raises(GroqUnavailable, match="GROQ_MAX_REQUEST_TOKENS"):
        groq(repo, http)("s", "u", 3600)
    assert http.calls == []


def test_groq_stops_at_the_daily_request_limit(repo):
    from edge.groq import GroqUnavailable

    for _ in range(3):
        repo.record_usage(None, "groq", "cross_check", "llm", 1, cached=False)
    http = FakeHttp()
    with pytest.raises(GroqUnavailable, match="daily Groq request limit"):
        groq(repo, http, rpd=3)("s", "u", 10)
    assert http.calls == []


def test_groq_stops_at_the_daily_token_limit(repo):
    from edge.groq import GroqUnavailable

    repo.record_usage(None, "groq_tokens", "cross_check", "tokens", 199000, cached=False)
    with pytest.raises(GroqUnavailable, match="daily Groq token limit"):
        groq(repo, FakeHttp())("s", "u", 1000)


def test_groq_errors_name_the_status_never_the_body(repo):
    from edge.groq import GroqUnavailable

    with pytest.raises(GroqUnavailable) as e:
        groq(repo, FakeHttp(status=429))("s", "u", 10)
    assert "429" in str(e.value) and "secret" not in str(e.value)


def test_groq_reply_cut_off_is_named_even_with_some_text(repo):
    from edge.groq import GroqUnavailable

    with pytest.raises(GroqUnavailable, match="cut off"):
        groq(repo, FakeHttp(content='{"verdicts": [{"id"', finish="length"))("s", "u", 10)


def test_groq_empty_answer_names_the_finish_reason(repo):
    from edge.groq import GroqUnavailable

    with pytest.raises(GroqUnavailable, match="finish reason: length"):
        groq(repo, FakeHttp(content="", finish="length"))("s", "u", 10)


def test_groq_settings_come_from_configuration(monkeypatch):
    import config

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_MODEL", "m")
    assert config.groq_settings() is None
    monkeypatch.setenv("GROQ_API_KEY", "k")
    s = config.groq_settings()
    assert (s.rpm, s.rpd, s.tpm, s.tpd) == (10, 100, 8000, 200000)
    assert (s.max_request_tokens, s.max_output_tokens) == (5000, 2500)
    assert s.reasoning_effort == "medium"
    monkeypatch.setenv("GROQ_MAX_REQUEST_TOKENS", "9000")
    with pytest.raises(config.ConfigError, match="GROQ_TPM_LIMIT"):
        config.groq_settings()
    monkeypatch.setenv("GROQ_MAX_REQUEST_TOKENS", "5000")
    monkeypatch.setenv("GROQ_MAX_OUTPUT_TOKENS", "6000")
    with pytest.raises(config.ConfigError, match="GROQ_MAX_OUTPUT_TOKENS"):
        config.groq_settings()
    monkeypatch.setenv("GROQ_MAX_OUTPUT_TOKENS", "x")
    with pytest.raises(config.ConfigError):
        config.groq_settings()


def test_confirmed_items_are_those_with_every_claim_supported():
    r = run(FakeAsk(reject={"N1:match"}))
    # N1's match was rejected; N2 (need only) and the timing signal were supported.
    assert r.confirmed == ["N2", "timing:0"]
    partly = run(FakeAsk(fail_ids={"timing:0"}), prompt_tokens=estimate_tokens(SYSTEM) + 250)
    assert "timing:0" not in partly.confirmed  # unchecked is not confirmed
    assert run(FakeAsk(fail_on=set(range(100)))).confirmed == []


def test_prompt_ids_never_show_internal_ids():
    """Live run 235bd45d: "CLAIM N3:match: ..." was answered as "N3" and lost."""
    claims = build_claims(matrix(), outcome(), REVIEW, SOURCES)
    text = user_prompt(claims)
    assert "CLAIM C1:" in text and "CLAIM C5:" in text and "ids C1 to C5" in text
    for c in claims:
        assert f"CLAIM {c.id}" not in text


@pytest.mark.parametrize("ref_", ["C2", "c2", "2", 2, "CLAIM C2", " C2 "])
def test_reply_ids_are_read_leniently(ref_):
    replies = [json.dumps({"verdicts": [{"id": ref_, "supported": "false", "reason": "no"}]})]
    r = run(lambda s, u, t, schema=None: replies.pop() if replies else "{}")  # first batch only
    second = build_claims(matrix(), outcome(["N2"]), REVIEW, SOURCES)[1].id
    assert [(v.id, v.supported) for v in r.verdicts] == [(second, False)]


def test_unknown_reply_ids_are_ignored_and_the_reply_is_quoted():
    reply = json.dumps(
        {"verdicts": [{"id": "N1:match", "supported": True}, {"id": "C99", "supported": True}]}
    )
    r = run(lambda s, u, t, schema=None: reply)
    assert r.verdicts == [] and r.check_status == NOT_CHECKED
    assert 'reply began: "{"verdicts": [{"id": "N1:match"' in r.failures[0]


def test_a_challenge_is_judged_as_the_finding_being_wrong():
    """Live runs 6747ebb4 and 6507cde5: the Skeptic's reason agreed with the timing signal
    it challenged; the claim now asks whether the text shows the finding is wrong."""
    claim = build_claims(matrix(), outcome(), REVIEW, SOURCES)[-1].claim
    need = next(n for n in matrix()["needs"] if n["id"] == "N2")
    assert claim.startswith("The quoted text shows this finding is wrong: the client need")
    assert f'"{need["statement"]}" is matched None by the principal' in claim
    assert claim.endswith("The challenger argues: Bread meets the budget need")
    timing = dict(REVIEW, accepted=[dict(REVIEW["accepted"][0], item="timing:0")])
    claim = build_claims(matrix(), outcome(), timing, SOURCES)[-1].claim
    assert "is a current project, tender, expansion, investment, leadership change, " in claim
    assert "(not a promotion, menu item or sales or traffic news)" in claim


def test_match_claims_use_the_scorers_definitions():
    """Live run 539b8de5: "fully meets" was judged as needing the text to state full
    fulfilment; Direct and Partial are now worded as the Scorer defines them."""
    m = matrix()
    claims = {c.id: c.claim for c in build_claims(m, outcome(), None, SOURCES)}
    label = next(n for n in m["needs"] if n["id"] == "N1")["match"]["label"]
    expected = (
        "as stated: it covers everything the need names, including any stated figure."
        if label == "Direct"
        else "addresses part, but not all, of the client need"
    )
    assert expected in claims["N1:match"] and "fully" not in claims["N1:match"]


def test_a_signal_dated_by_its_page_says_so_in_the_claim():
    from edge.crosscheck import build_claims

    m = {
        "timing": {
            "signals": [
                {"statement": "Opened a tender", "date": "2026-11-02", "within_window": True,
                 "date_read_by": "publish_date", "source_id": "research_page:x", "quote": "q"}
            ]
        }
    }  # fmt: skip
    [c] = build_claims(m, {}, None, {"research_page:x": "q"})
    assert c.claim.endswith("(dated 2026-11-02, the page's publish date).")


# ── rejections kept across passes (independent review, 2026-12-26) ──────────


def _second_pass(ask, previous, review=REVIEW):
    disputed = (review or {}).get("disputed") or []
    return cross_check(
        matrix(), outcome(disputed), review, SOURCES, model="m" if ask else None, ask=ask,
        prompt_tokens=3500, previous=previous,
    )  # fmt: skip


def test_a_rejection_stays_when_the_quote_is_the_same_even_if_the_wording_changed():
    first = run(FakeAsk(reject={"N1:match"})).model_dump()
    for c in first["claims"]:  # the claim's wording differed in the first pass
        if c["id"] == "N1:match":
            c["claim"] = "an older wording of the same claim"
    second = _second_pass(FakeAsk(), first)  # this pass would call it supported
    assert second.rejected_items == ["N1"] and "N1" in second.disputed
    assert "N1" not in second.confirmed


def test_a_rejection_is_judged_again_when_the_quote_is_different():
    first = run(FakeAsk(reject={"N1:match"})).model_dump()
    for c in first["claims"]:
        if c["id"] == "N1:match":
            c["evidence"][1]["quote"] = "a different service quote"
    second = _second_pass(FakeAsk(), first)
    assert second.rejected_items == [] and "N1" in second.confirmed


def test_rejections_and_dropped_challenges_stay_when_groq_is_unavailable():
    first = run(FakeAsk(reject={"N1:match", "challenge:0"})).model_dump()
    second = _second_pass(None, first)
    assert second.check_status == "Not cross-checked"
    assert second.rejected_items == ["N1"] and second.disputed == [
        "N1"
    ]  # N2's challenge stays dropped
    assert "earlier rejection" in second.reason
