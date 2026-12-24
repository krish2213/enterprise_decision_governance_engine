import pytest

from edge.evidence import Claim, normalise_text, verify_claims

SOURCES = {
    "web:overview:1": "Acme Corp operates  18,000 restaurants\nin 100 countries.",
    "doc:client:2": "Our priority for 2027 is reducing vendor count by 20%.",
}


def claim(quote, source_id="web:overview:1", dimension="target_size_fit", side="client"):
    return Claim(dimension=dimension, side=side, statement="s", source_id=source_id, quote=quote)


def test_normalise_text_whitespace_case_unicode():
    assert normalise_text("  Hello\u00a0\tWORLD \n") == "hello world"
    assert normalise_text("ﬁnance") == "finance"  # NFKC ligature
    assert normalise_text("Ｆｕｌｌ") == "full"  # full-width


def test_exact_match_verifies():
    r = verify_claims([claim("operates  18,000 restaurants")], SOURCES)
    assert len(r.verified) == 1 and r.dropped == []
    assert r.failure_rate == 0.0


def test_whitespace_and_case_differences_verify():
    r = verify_claims([claim("OPERATES 18,000 restaurants in 100 COUNTRIES")], SOURCES)
    assert len(r.verified) == 1


def test_missing_quote_is_dropped():
    r = verify_claims([claim("   ")], SOURCES)
    assert r.verified == [] and r.dropped[0].reason == "missing_quote"


def test_wrong_source_is_dropped():
    r = verify_claims([claim("reducing vendor count", source_id="web:overview:1")], SOURCES)
    assert r.dropped[0].reason == "quote_not_in_source"


def test_unknown_source_is_dropped():
    r = verify_claims([claim("operates", source_id="web:nope")], SOURCES)
    assert r.dropped[0].reason == "unknown_source"


def test_all_claims_dropped():
    r = verify_claims([claim("invented"), claim("", source_id="x")], SOURCES)
    assert r.verified == []
    assert r.failure_rate == 1.0
    assert r.total == 2


def test_no_claims_has_no_failure_rate():
    r = verify_claims([], SOURCES)
    assert r.total == 0 and r.failure_rate is None


def test_failure_rate_mixed():
    r = verify_claims([claim("operates"), claim("made up")], SOURCES)
    assert r.failure_rate == pytest.approx(0.5)


def test_verified_dimensions_by_side():
    r = verify_claims(
        [
            claim("operates", side="client"),
            claim(
                "reducing vendor count",
                source_id="doc:client:2",
                dimension="target_priority_demands",
            ),
        ],
        SOURCES,
    )
    assert r.has_verified("target_size_fit", "client")
    assert not r.has_verified("target_size_fit", "principal")
    assert r.has_verified("target_priority_demands", "client")


def test_summary_is_serialisable():
    r = verify_claims([claim("operates"), claim("nope")], SOURCES)
    s = r.summary()
    assert s["total"] == 2 and s["verified"] == 1 and s["dropped"] == 1
    assert s["dropped_claims"][0]["reason"] == "quote_not_in_source"


# ── Claims that cite sentence numbers: code copies the text ────────────────────

DOC = (
    "Burger King is a burger chain. The company's current strategic priorities include "
    "improving operational consistency. It also wants faster menu cycles. Revenue is $1.8B. "
    "It has 18,000 restaurants."
)


def cited(sentences, source_id="doc:bk", dimension="target_priority_demands", quote=""):
    return Claim(
        dimension=dimension,
        side="client",
        statement="Burger King's priorities include operational consistency.",
        source_id=source_id,
        quote=quote,
        sentences=sentences,
    )


def test_cited_sentence_text_is_copied_by_code():
    r = verify_claims([cited([2])], {"doc:bk": DOC})
    [c] = r.verified
    assert c.quote == (
        "The company's current strategic priorities include improving operational consistency."
    )


def test_a_reworded_quote_is_replaced_by_the_cited_sentence():
    """Run 8293f485: the agent wrote "Burger King's" for "The company's". With a sentence
    number the agent's wording no longer matters."""
    r = verify_claims(
        [cited([2], quote="Burger King's current strategic priorities")], {"doc:bk": DOC}
    )
    assert len(r.verified) == 1 and r.verified[0].quote.startswith("The company's")


def test_adjacent_sentences_give_one_exact_span():
    r = verify_claims([cited([3, 2])], {"doc:bk": DOC})
    quote = r.verified[0].quote
    assert quote in DOC and quote.startswith("The company's") and quote.endswith("menu cycles.")


def test_separate_sentences_are_joined_and_each_part_is_exact():
    """Live run 1d783f89: an agent cited [2, 8] for one fact; that is allowed now."""
    r = verify_claims([cited([4, 1])], {"doc:bk": DOC})
    quote = r.verified[0].quote
    assert quote == "Burger King is a burger chain. \u2026 Revenue is $1.8B."
    assert all(part in DOC for part in quote.split(" \u2026 "))


def test_more_than_three_sentences_are_dropped():
    r = verify_claims([cited([1, 2, 4, 5])], {"doc:bk": DOC})
    assert r.verified == [] and r.dropped[0].reason == "too_many_sentences"


def test_a_sentence_number_outside_the_source_is_dropped():
    r = verify_claims([cited([9])], {"doc:bk": DOC})
    assert r.dropped[0].reason == "unknown_sentence"
    r = verify_claims([cited([0])], {"doc:bk": DOC})
    assert r.dropped[0].reason == "unknown_sentence"


def test_cited_sentences_need_a_known_source():
    r = verify_claims([cited([1], source_id="doc:other")], {"doc:bk": DOC})
    assert r.dropped[0].reason == "unknown_source"


def test_unknown_dimension_is_dropped_with_a_reason():
    c = cited([2], dimension="target_financial_stability_indicator")
    r = verify_claims([c], {"doc:bk": DOC}, dimensions={"target_priority_demands"})
    assert r.verified == [] and r.dropped[0].reason == "unknown_dimension"


def test_every_verified_cited_quote_is_an_exact_slice_of_its_source():
    claims = [cited([n]) for n in range(1, 6)] + [cited([1, 2]), cited([3, 4, 5]), cited([1, 5])]
    r = verify_claims(claims, {"doc:bk": DOC})
    assert len(r.verified) == len(claims)
    assert all(part in DOC for c in r.verified for part in c.quote.split(" \u2026 "))


def test_unrelated_sentences_are_never_joined_to_read_as_one_quote():
    """Sentences 1 and 4 are unrelated: they stay two separate parts, each an exact
    slice, and their joined text never appears in the source as if it were one quote."""
    r = verify_claims([cited([1, 4])], {"doc:bk": DOC})
    [c] = r.verified
    assert c.quote_parts == ["Burger King is a burger chain.", "Revenue is $1.8B."]
    assert all(part in DOC for part in c.quote_parts)
    assert "Burger King is a burger chain. Revenue is $1.8B." not in DOC
    assert "Burger King is a burger chain. Revenue is $1.8B." not in c.quote
    assert c.quote == " \u2026 ".join(c.quote_parts)


def test_adjacent_sentences_stay_one_part():
    r = verify_claims([cited([2, 3])], {"doc:bk": DOC})
    [c] = r.verified
    assert len(c.quote_parts) == 1 and c.quote_parts[0] == c.quote and c.quote in DOC
