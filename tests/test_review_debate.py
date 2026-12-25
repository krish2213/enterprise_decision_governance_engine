"""The review (decision 0012, E2 step 6): the Advocate and the Skeptic challenge need
labels, deal-breaker findings and timing signals; a deterministic arbiter marks an item
disputed only when its challenge cites a verified opposing quote. Fake LLM only."""

import json

import pytest

from edge.outcome import decide
from edge.review import ReviewResult, challengeable, check_challenges, review

SOURCES = {
    "client_doc:c": "We need partners serving at least 5,000 locations. We run 7,000 restaurants.",
    "principal_doc:p": "We support over 4,000 QSR locations. We provide flame-grilling technology.",
    "news:n": "Burger King expands with Walmart | published 2026-12-19 | Example News",
    "web_company_overview:w": "One here. Two here. Three here. Four here.",
}


def matrix():
    return {
        "services": [{"id": "S1"}, {"id": "S2"}],
        "needs": [
            {
                "id": "N1",
                "statement": "Partners serving 5,000 locations",
                "kind": "stated_priority",
                "quote": "We need partners serving at least 5,000 locations.",
                "match": {"label": "Direct", "reason": "fits", "service_id": "S1"},
            },
            {
                "id": "N2",
                "statement": "Digital delivery",
                "kind": "stated_priority",
                "quote": "x",
                "match": {"label": "None", "reason": "no service", "service_id": None},
            },
        ],
        "facts": [],
        "timing": {
            "window_months": 6,
            "signals": [
                {"statement": "Walmart expansion", "date": "2026-12-19", "within_window": True}
            ],
        },
        "deal_breaker_settings": {
            "min_employees": {"value": 100, "source": "default"},
            "unsupported_regulations": {"values": [], "applies": False},
        },
        "dropped": [],
    }


KINDS = {"client_doc", "news", "principal_doc"}


def decide_with(disputed):
    return decide(matrix(), source_kinds=KINDS, failed_stages=set(), disputed=disputed)


def asker(replies: dict):
    calls = []

    def ask(role, system, user):
        calls.append((role, system, user))
        reply = replies[role]
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)

    ask.calls = calls
    return ask


def run(replies, **kw):
    ask = asker(replies)
    result = review(matrix(), decide_with(set()), SOURCES, decide_with, ask=ask, **kw)
    return result, ask


SKEPTIC_N1 = {
    "item": "N1",
    "reason": "The principal supports 4,000 locations, fewer than the 5,000 required.",
    "source_id": "principal_doc:p",
    "sentences": [1],
}
EMPTY = {"challenges": []}


def test_items_each_role_may_challenge():
    targets = challengeable(matrix(), decide_with(set()))
    assert targets["skeptic"] == {"N1", "timing:0", "size", "distress"}
    assert targets["advocate"] == {"N2"}


def test_a_verified_challenge_disputes_the_item_and_the_outcome_is_decided_again():
    result, ask = run({"advocate": EMPTY, "skeptic": {"challenges": [SKEPTIC_N1]}})
    assert result.review_status == "completed"
    assert result.disputed == ["N1"]
    assert result.accepted[0].quote == "We support over 4,000 QSR locations."
    assert (result.outcome_before, result.outcome_after) == ("Pursue", "Qualify Further")
    assert (result.rule_before, result.rule_after) == (6, 4)
    assert [c[0] for c in ask.calls] == ["advocate", "skeptic"]


@pytest.mark.parametrize(
    "challenge, reason",
    [
        ({**SKEPTIC_N1, "item": "N9"}, "unknown_item"),
        ({**SKEPTIC_N1, "item": "N2"}, "not_challengeable"),  # a None label is the Advocate's
        ({**SKEPTIC_N1, "source_id": "principal_doc:missing"}, "unknown_source"),
        ({**SKEPTIC_N1, "sentences": [9]}, "unknown_sentence"),
        (
            {**SKEPTIC_N1, "source_id": "web_company_overview:w", "sentences": [1, 2, 3, 4]},
            "too_many_sentences",
        ),
        ({**SKEPTIC_N1, "reason": " "}, "missing_reason"),
        ("not a dict", "not_an_object"),
    ],
)
def test_unverified_or_misdirected_challenges_are_rejected(challenge, reason):
    accepted, rejected = check_challenges(
        "skeptic", [challenge], challengeable(matrix(), decide_with(set())), SOURCES
    )
    assert accepted == []
    assert rejected[0].reason == reason


def test_duplicates_and_more_than_three_are_rejected():
    many = [SKEPTIC_N1, SKEPTIC_N1] + [
        {**SKEPTIC_N1, "item": i} for i in ("timing:0", "size", "distress")
    ]
    accepted, rejected = check_challenges(
        "skeptic", many, challengeable(matrix(), decide_with(set())), SOURCES
    )
    assert [c.item for c in accepted] == ["N1", "timing:0", "size"]
    assert [r.reason for r in rejected] == ["duplicate", "over_limit"]


def test_a_bare_source_kind_resolves_when_unique():
    ch = {**SKEPTIC_N1, "source_id": "principal_doc"}
    accepted, _ = check_challenges(
        "skeptic", [ch], challengeable(matrix(), decide_with(set())), SOURCES
    )
    assert accepted[0].source_id == "principal_doc:p"


def test_advocate_can_dispute_a_none_label():
    ch = {"item": "N2", "reason": "r", "source_id": "client_doc:c", "sentences": [2]}
    result, _ = run({"advocate": {"challenges": [ch]}, "skeptic": EMPTY})
    assert result.disputed == ["N2"]


def test_no_accepted_challenge_leaves_the_outcome():
    result, _ = run({"advocate": EMPTY, "skeptic": EMPTY})
    assert result.review_status == "completed" and result.disputed == []
    assert result.outcome_after == result.outcome_before == "Pursue"
    assert "no challenge" in result.summary.lower()


@pytest.mark.parametrize(
    "replies",
    [
        {"advocate": RuntimeError("quota"), "skeptic": EMPTY},
        {"advocate": EMPTY, "skeptic": "not json"},
        {"advocate": {"other": []}, "skeptic": EMPTY},
    ],
)
def test_a_role_error_or_unparseable_reply_fails_the_review(replies):
    result, _ = run(replies)
    assert result.review_status == "failed"
    assert result.review_error
    assert result.outcome_after is None  # a failed review never reads as "no change"


def test_review_without_an_llm_fails():
    result = review(matrix(), decide_with(set()), SOURCES, decide_with, ask=None)
    assert result.review_status == "failed"


def test_debate_off_is_reported_as_disabled():
    result, ask = run({"advocate": EMPTY, "skeptic": EMPTY}, debate=False)
    assert result.review_status == "disabled" and ask.calls == []
    assert result.outcome_after == "Pursue"


def test_nothing_to_challenge_is_skipped_without_llm_calls():
    empty = {
        **matrix(),
        "needs": [],
        "timing": {"signals": []},
        "deal_breaker_settings": {"unsupported_regulations": {"values": []}},
    }
    first = decide(empty, source_kinds=set(), failed_stages={"search", "news"}, disputed=set())
    ask = asker({})
    result = review(empty, first, SOURCES, lambda d: first, ask=ask)
    assert result.review_status == "skipped" and ask.calls == []


def test_untrusted_text_is_wrapped_and_the_roles_are_warned():
    _, ask = run({"advocate": EMPTY, "skeptic": EMPTY})
    role, system, user = ask.calls[0]
    assert "untrusted_data" in system  # the notice names the delimiters
    assert '<untrusted_data kind="news" source_id="news:n">' in user
    assert "[1]" in user  # sources are shown as numbered sentences


def test_result_validates_as_its_model():
    result, _ = run({"advocate": EMPTY, "skeptic": {"challenges": [SKEPTIC_N1]}})
    assert ReviewResult.model_validate(result.model_dump()).disputed == ["N1"]
