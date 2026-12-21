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
