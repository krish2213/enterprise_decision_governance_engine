"""First-call questions: open items in, only questions about listed items out."""

from edge.outreach import MAX_QUESTIONS, keep_questions, open_items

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


def test_only_questions_about_listed_items_are_kept():
    items = open_items(OUTCOME)
    kept, dropped = keep_questions(
        [
            {"about": "q2", "question": "Is  a cloud move planned?"},
            {"about": "Q2", "question": "Second on the same item"},
            {"about": "Q9", "question": "Made-up item"},
            {"about": "Q1", "question": ""},
        ],
        items,
    )
    assert kept == [
        {
            "about": "Q2",
            "open_item": "N2 is Unknown: cloud migration",
            "question": "Is a cloud move planned?",
        }
    ]
    assert dropped == 3


def test_at_most_five_questions():
    items = [{"id": f"Q{i}", "text": f"gap {i}"} for i in range(1, 9)]
    kept, dropped = keep_questions([{"about": i["id"], "question": "q"} for i in items], items)
    assert len(kept) == MAX_QUESTIONS and dropped == 3
