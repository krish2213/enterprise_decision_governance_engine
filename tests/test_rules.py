import pytest

from edge import rules
from edge.profiles import ScaleFigures


def test_size_fit_meets_minimum():
    assert rules.size_fit(ScaleFigures(locations=500), ScaleFigures(locations=18000)) == 1.0


def test_size_fit_partial_credit_and_mean():
    m = ScaleFigures(locations=500, annual_revenue_usd=5e6)
    c = ScaleFigures(locations=250, annual_revenue_usd=1e7)
    assert rules.size_fit(m, c) == pytest.approx((0.5 + 1.0) / 2)


def test_size_fit_unknown_when_no_comparable_figure():
    assert rules.size_fit(ScaleFigures(locations=500), ScaleFigures(employees=10)) is None


def test_scale_rejects_negative():
    with pytest.raises(ValueError):
        ScaleFigures(employees=-1)


@pytest.mark.parametrize(
    "health,expected",
    [("strong", 1.0), ("stable", 0.75), ("stressed", 0.35), ("distressed", 0.0), ("unknown", None)],
)
def test_financial_fit(health, expected):
    assert rules.financial_fit(health) == expected


def test_risk_fit_matrix_and_unknown():
    assert rules.risk_fit("high", "low") == 0.0
    assert rules.risk_fit("moderate", "moderate") == 1.0
    assert rules.risk_fit("unknown", "low") is None
    assert rules.risk_fit("low", "unknown") is None


def test_regulatory_fit_overlap_normalised():
    assert rules.regulatory_fit(["ISO 22000", "FDA"], ["iso-22000", "Halal"]) == 0.5
    assert rules.regulatory_fit([], ["FDA"]) is None
    assert rules.regulatory_fit(["FDA"], []) is None


def test_regulatory_fit_full_overlap():
    assert rules.regulatory_fit(["FDA", "Halal", "Kosher"], ["kosher", "HALAL", "fda"]) == 1.0


def test_regulatory_fit_partial_overlap():
    assert rules.regulatory_fit(["FDA", "Halal"], ["FDA", "Kosher", "GDPR", "Halal"]) == 0.5


def test_regulatory_fit_no_overlap_is_zero_not_unknown():
    assert rules.regulatory_fit(["ISO 22000"], ["GDPR", "HIPAA"]) == 0.0


@pytest.mark.parametrize(
    "principal,client",
    [
        ("US FDA", "FDA"),
        ("U.S. FDA", "FDA/USDA"),
        ("Food and Drug Administration", "fda"),
        ("EU EFSA", "EFSA"),
        ("European Food Safety Authority", "EU EFSA"),
        ("BRCGS", "BRC Global Standards"),
        ("Halal", "Halal certification"),
        ("Kosher", "Kosher requirements"),
        ("ISO 22000", "ISO-22000 standard"),
        ("ＦＤＡ", "FDA"),  # full-width letters (NFKC)
    ],
)
def test_regulatory_fit_aliases(principal, client):
    assert rules.regulatory_fit([principal], [client]) == 1.0


def test_regulatory_fit_aliases_stay_distinct():
    assert rules.regulatory_fit(["USDA"], ["FDA"]) == 0.0
    assert rules.regulatory_fit(["EFSA"], ["FDA"]) == 0.0


def test_regulatory_fit_only_generic_words_is_unknown():
    assert rules.regulatory_fit(["FDA"], ["Standards", "compliance"]) is None


def test_regulatory_fit_smoke_run_640a0f19_reconstruction():
    # Lists reconstructed from the two verified quotes of run 640a0f19 (the typed
    # lists themselves were not stored). Before the alias table this scored 0.0.
    principal = ["US FDA", "EU EFSA", "Halal", "Kosher", "ISO 22000", "BRCGS"]
    client = ["FDA/USDA", "EU food safety standards", "Halal certification", "Kosher requirements"]
    # "EU food safety standards" is not aliased to EFSA (different wording of a
    # broader regime), so 3 of 4 client frameworks match.
    assert rules.regulatory_fit(principal, client) == 0.75


def test_long_term_fit():
    assert rules.long_term_fit("expanding") == 1.0
    assert rules.long_term_fit("contracting") == 0.2
    assert rules.long_term_fit("unknown") is None
