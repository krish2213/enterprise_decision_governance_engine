"""Sentence citations: code copies the cited text (decision 0012)."""

from edge.evidence import QUOTE_JOIN, cited_quote

DOC = (
    "Burger King is a burger chain. The company's current strategic priorities include "
    "improving operational consistency. It also wants faster menu cycles. Revenue is $1.8B. "
    "It has 18,000 restaurants."
)


def test_cited_sentence_text_is_copied_by_code():
    """Run 8293f485: the agent wrote "Burger King's" for "The company's". With a sentence
    number the agent's wording no longer matters."""
    assert cited_quote(DOC, [2]) == (
        ["The company's current strategic priorities include improving operational consistency."],
        None,
    )


def test_adjacent_sentences_give_one_exact_span():
    parts, _ = cited_quote(DOC, [3, 2])
    assert len(parts) == 1 and parts[0] in DOC
    assert parts[0].startswith("The company's") and parts[0].endswith("menu cycles.")


def test_unrelated_sentences_are_never_joined_to_read_as_one_quote():
    """Sentences 1 and 4 are unrelated: they stay two separate parts, each an exact
    slice, and their joined text never appears in the source as if it were one quote."""
    parts, _ = cited_quote(DOC, [1, 4])
    assert parts == ["Burger King is a burger chain.", "Revenue is $1.8B."]
    assert "Burger King is a burger chain. Revenue is $1.8B." not in DOC
    assert QUOTE_JOIN.join(parts) == "Burger King is a burger chain. \u2026 Revenue is $1.8B."


def test_more_than_three_sentences_are_refused():
    assert cited_quote(DOC, [1, 2, 4, 5]) == (None, "too_many_sentences")


def test_a_sentence_number_outside_the_source_is_refused():
    assert cited_quote(DOC, [9]) == (None, "unknown_sentence")
    assert cited_quote(DOC, [0]) == (None, "unknown_sentence")
    assert cited_quote(DOC, []) == (None, "unknown_sentence")


def test_every_cited_part_is_an_exact_slice_of_its_source():
    for numbers in ([1], [2], [3], [4], [5], [1, 2], [3, 4, 5], [1, 5], [1, 3, 5]):
        parts, reason = cited_quote(DOC, numbers)
        assert reason is None and all(p in DOC for p in parts)
