"""The small repairs of edge's own texts (owner, 2027-01-02, decision 0023)."""

import pytest

from edge.our_words import NAMES_RULE, finding, named, news_quote


@pytest.mark.parametrize(
    "text, expected",
    [
        ("The principal covers this need.", "FlameX Foods covers this need."),
        ("It fits the client\u2019s plans.", "It fits Jollibee\u2019s plans."),
        ("The principal's document says so.", "FlameX Foods\u2019 document says so."),
        ("The principal company and the client company", "FlameX Foods and Jollibee"),
        # Ordinary English and quotes stay as they are.
        ("The principal reason is a growing client base.",) * 2,
        ("It says \u201cthe client must agree\u201d.",) * 2,
        (None, ""),
    ],
)
def test_the_two_companies_go_by_their_names(text, expected):
    assert named(text, "Jollibee", "FlameX Foods") == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("plans to expand delivery.", "Plans to expand delivery"),
        ("Opening a store.,", "Opening a store"),
        ("a first store in the U.S.", "A first store in the U.S."),
        ("Holds Halal., ISO 22000.", "Holds Halal, ISO 22000"),
        ("eBay plans a store.", "eBay plans a store"),
        ("", ""),
    ],
)
def test_a_finding_is_one_clean_line(text, expected):
    got = finding(text, ("eBay",))
    assert got == expected and ".," not in got


@pytest.mark.parametrize(
    "quote, about, expected",
    [
        ("Acme opens a store | published 14 Oct 2026 | news.example", "", "Acme opens a store"),
        (
            "Acme news | The firm will expand its delivery service. | published 2 days ago | x",
            "Acme plans to expand delivery",
            "The firm will expand its delivery service.",
        ),
        ("A plain sentence.", "", "A plain sentence."),
        (None, "", None),
    ],
)
def test_a_news_quote_is_the_headline_or_the_sentence(quote, about, expected):
    assert news_quote(quote, about) == expected


def test_the_prompts_ask_for_names():
    import inspect

    import main
    from edge import writers

    assert NAMES_RULE in writers._COMMON and "NAMES_RULE" in inspect.getsource(main)
