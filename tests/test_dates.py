"""News dates turned into calendar dates against the time the news was fetched."""

from datetime import date

import pytest

from edge.dates import news_date

FETCHED = date(2026, 12, 20)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("3 days ago", "2026-12-17"),
        ("1 day ago", "2026-12-19"),
        ("5 hours ago", "2026-12-20"),
        ("40 mins ago", "2026-12-20"),
        ("2 weeks ago", "2026-12-06"),
        ("1 month ago", "2026-11"),  # month precision only
        ("3 months ago", "2026-09"),
        ("1 year ago", "2025"),
        ("Dec 1, 2026", "2026-12-01"),
        ("December 1, 2026", "2026-12-01"),
        ("1 Dec 2026", "2026-12-01"),
        ("2026-12-01", "2026-12-01"),
        ("Sep 30, 2026", "2026-09-30"),
        ("yesterday-ish", None),
        ("", None),
        (None, None),
    ],
)
def test_news_date(raw, expected):
    assert news_date(raw, FETCHED) == expected
