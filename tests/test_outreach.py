"""The open items of an outcome, and what the first call should settle."""

from edge.outreach import MAX_QUESTIONS, open_items, question_items

OUTCOME = {
    "could_change": [{"text": "If N1 is cleared of its dispute: Pursue (rule 6)."}],
    "gaps": [
        {"kind": "need", "text": "N2 is Unknown: cloud migration"},
        {"kind": "disputed", "text": "N1 is disputed (by the review or the cross-check)."},
        {"kind": "verification", "text": "1 item(s) failed verification and were left out."},
        {"kind": "need", "text": "N2 is Unknown: cloud migration"},
    ],
}


def test_open_items_put_what_could_change_first_and_skip_verification():
    assert open_items(OUTCOME) == [
        {"id": "Q1", "text": "If N1 is cleared of its dispute: Pursue (rule 6)."},
        {"id": "Q2", "text": "N2 is Unknown: cloud migration"},
        {"id": "Q3", "text": "N1 is disputed (by the review or the cross-check)."},
    ]


def test_no_open_items():
    assert open_items({}) == []


def kinds(outcome, matrix=None, rejected=frozenset()):
    return [(i["id"], i["kind"], i["outcome"]) for i in question_items(outcome, matrix, rejected)]


NEEDS = {"needs": [{"id": "N1", "statement": "Cut waste", "match": {"label": "Partial"}}]}


def test_question_items_say_what_to_settle_and_the_best_outcome_the_rules_stored():
    outcome = {
        "outcome": "Qualify Further",
        "could_change": [
            {"item": "N1", "text": "a", "kind": "need", "outcome": o}
            for o in ("Do Not Pursue", "Monitor", "Pursue")
        ],
        "gaps": [{"kind": "size", "text": "No quoted headcount; not checked."}],
    }
    assert kinds(outcome, NEEDS) == [("Q1", "need", "Pursue"), ("Q2", "size", None)]
    worse = outcome | {"could_change": [{"item": "N1", "text": "a", "outcome": "Do Not Pursue"}]}
    assert kinds(worse, NEEDS)[0][2] is None  # a worse result is never held out as a prospect


def test_there_is_always_something_to_ask():
    assert kinds({"outcome": "Insufficient Evidence"}, {})[0] == ("Q1", "no_need", None)
    assert kinds({"outcome": "Pursue"}, NEEDS) == [("Q1", "next", None)]


def test_at_most_five_question_items():
    gaps = [{"kind": "need", "id": f"N{i}", "text": f"gap {i}"} for i in range(1, 9)]
    assert len(question_items({"gaps": gaps}, NEEDS)) == MAX_QUESTIONS
