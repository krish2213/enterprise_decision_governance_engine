"""Source registration helpers."""


def test_is_missing():
    from edge.sources import is_missing

    for t in [
        None,
        "",
        "  ",
        "not_available",
        "Not_Available",
        "N/A",
        "unknown",
        "not_available — timeout",
        "none",
    ]:
        assert is_missing(t), t
    assert not is_missing("18,000 locations")
