"""The six ordered outcome rules (decision 0012, E2 step 5). Pure code, no LLM."""

import pytest

from edge.outcome import (
    DO_NOT_PURSUE,
    INSUFFICIENT,
    MONITOR,
    PURSUE,
    QUALIFY,
    RUBRIC_VERSION,
    decide,
)

KINDS = {"client_doc", "news", "principal_doc", "web_company_size_and_scale"}


def need(id_="N1", label="Direct", kind="stated_priority"):
    return {"id": id_, "statement": f"need {id_}", "kind": kind, "match": {"label": label}}


def fact(kind, value, quote=None, date=None):
    return {"kind": kind, "value": value, "quote": quote or value, "date": date, "source_id": "x:1"}


def matrix(needs=None, services=1, facts=(), timing=None, min_employees=100, regs=()):
    signals = (
        timing
        if timing is not None
        else [{"statement": "Tender", "date": "2026-12-01", "within_window": True}]
    )
    return {
        "services": [{"id": f"S{i + 1}"} for i in range(services)],
        "needs": needs if needs is not None else [need()],
        "facts": list(facts),
        "timing": {"window_months": 6, "signals": signals},
        "deal_breaker_settings": {
            "min_employees": {"value": min_employees, "source": "default"},
            "unsupported_regulations": {"values": list(regs), "applies": bool(regs)},
        },
        "dropped": [],
    }


def run(m, kinds=KINDS, failed=(), disputed=()):
    return decide(m, source_kinds=set(kinds), failed_stages=set(failed), disputed=set(disputed))


# ── each rule ────────────────────────────────────────────────────────────────


def test_rule_6_pursue_when_everything_holds():
    r = run(matrix(facts=[fact("employees", "12,000 employees")]))
    assert (r["outcome"], r["rule"]) == (PURSUE, 6)
    assert r["rubric_version"] == RUBRIC_VERSION


def test_rule_1_size_below_minimum():
    r = run(matrix(facts=[fact("employees", "40 employees")]))
    assert (r["outcome"], r["rule"]) == (DO_NOT_PURSUE, 1)
    assert r["deal_breakers"]["size"]["status"] == "proven"
    assert r["deal_breakers"]["size"]["figure"] == 40


def test_rule_1_unsupported_regulation():
    r = run(matrix(facts=[fact("regulation", "FedRAMP Moderate")], regs=["FedRAMP"]))
    assert (r["outcome"], r["rule"]) == (DO_NOT_PURSUE, 1)
    assert r["deal_breakers"]["regulation"]["status"] == "proven"


def test_rule_1_dated_financial_distress():
    r = run(matrix(facts=[fact("financial_distress", "Chapter 11 filing", date="2026-10-02")]))
    assert (r["outcome"], r["rule"]) == (DO_NOT_PURSUE, 1)
    assert r["deal_breakers"]["distress"]["status"] == "proven"


def test_rule_2_no_need():
    assert run(matrix(needs=[]))["rule"] == 2
    assert run(matrix(needs=[]))["outcome"] == INSUFFICIENT


def test_rule_2_no_service():
    assert (run(matrix(services=0))["outcome"], run(matrix(services=0))["rule"]) == (
        INSUFFICIENT,
        2,
    )


def test_rule_3_every_need_none():
    r = run(matrix(needs=[need("N1", "None"), need("N2", "None")]))
    assert (r["outcome"], r["rule"]) == (DO_NOT_PURSUE, 3)


def test_rule_4_no_direct_match_on_a_stated_priority():
    needs = [need("N1", "Partial"), need("N2", "Direct", kind="passing_mention")]
    r = run(matrix(needs=needs))
    assert (r["outcome"], r["rule"]) == (QUALIFY, 4)


def test_rule_4_a_deal_breaker_check_is_unknown():
    # web search failed and no document gives a size: the size check is unknown
    r = run(matrix(), kinds={"news", "principal_doc"}, failed={"search"})
    assert r["deal_breakers"]["size"]["status"] == "unknown"
    assert (r["outcome"], r["rule"]) == (QUALIFY, 4)


def test_rule_5_monitor_without_a_dated_signal_in_window():
    signals = [
        {"statement": "Old", "date": "2025-01-01", "within_window": False},
        {"statement": "Undated", "date": None, "within_window": False},
    ]
    r = run(matrix(timing=signals))
    assert (r["outcome"], r["rule"]) == (MONITOR, 5)


# ── order: the first matching rule wins ──────────────────────────────────────


def test_deal_breaker_beats_insufficient_evidence():
    r = run(matrix(needs=[], facts=[fact("employees", "12 employees")]))
    assert r["rule"] == 1


def test_insufficient_evidence_beats_all_none():
    assert run(matrix(needs=[], services=0))["rule"] == 2


def test_all_none_beats_qualify_further_and_monitor():
    r = run(
        matrix(needs=[need("N1", "None")], timing=[]), kinds={"principal_doc"}, failed={"search"}
    )
    assert r["rule"] == 3


def test_qualify_further_beats_monitor():
    assert run(matrix(needs=[need("N1", "Partial")], timing=[]))["rule"] == 4


# ── what counts as unknown, checked or not applicable ───────────────────────


def test_no_headcount_found_is_checked_not_unknown():
    r = run(matrix())
    assert r["deal_breakers"]["size"]["status"] == "not_found"
    assert r["rule"] == 6
    assert any(g["kind"] == "size" for g in r["gaps"])


def test_headcount_figure_must_be_in_its_quote():
    r = run(matrix(facts=[fact("employees", "40 employees", quote="A small team runs it.")]))
    assert r["deal_breakers"]["size"]["status"] == "not_found"
    assert r["rule"] == 6


@pytest.mark.parametrize(
    "value, figure",
    [("150,000 employees", 150000), ("about 1.2 million staff", 1200000), ("12k people", 12000)],
)
def test_headcount_figures_are_read(value, figure):
    r = run(matrix(facts=[fact("employees", value)]))
    assert r["deal_breakers"]["size"]["figure"] == figure


def test_the_largest_quoted_headcount_decides():
    facts = [fact("employees", "50 employees"), fact("employees", "9,000 employees")]
    r = run(matrix(facts=facts))
    assert r["deal_breakers"]["size"]["status"] == "clear" and r["rule"] == 6


def test_empty_regulation_list_is_not_applicable():
    r = run(matrix(facts=[fact("regulation", "HIPAA")]))
    assert r["deal_breakers"]["regulation"]["status"] == "not_applicable"
    assert r["rule"] == 6


def test_undated_distress_is_a_gap_not_a_deal_breaker():
    r = run(matrix(facts=[fact("financial_distress", "going-concern doubts")]))
    assert r["deal_breakers"]["distress"]["status"] == "clear"
    assert r["rule"] == 6
    assert any(g["kind"] == "distress" for g in r["gaps"])


def test_distress_unknown_only_when_its_sources_failed():
    r = run(matrix(), kinds={"client_doc", "principal_doc"}, failed={"news", "search"})
    assert r["deal_breakers"]["distress"]["status"] == "unknown"
    ok = run(matrix(), kinds={"client_doc", "principal_doc"}, failed=())
    assert ok["deal_breakers"]["distress"]["status"] == "clear"


# ── disputed items (the review marks them; step 6 and E3) ───────────────────


def test_a_disputed_deal_breaker_cannot_prove_and_makes_qualify_further():
    r = run(matrix(facts=[fact("employees", "40 employees")]), disputed={"size"})
    assert r["deal_breakers"]["size"]["status"] == "disputed"
    assert (r["outcome"], r["rule"]) == (QUALIFY, 4)


def test_a_disputed_direct_match_does_not_count_towards_pursue():
    r = run(matrix(needs=[need("N1", "Direct"), need("N2", "Partial")]), disputed={"N1"})
    assert r["rule"] == 4


def test_gaps_list_unknown_and_partial_needs_and_undated_timing():
    needs = [need("N1"), need("N2", "Unknown"), need("N3", "Partial")]
    signals = [
        {"statement": "Tender", "date": "2026-12-01", "within_window": True},
        {"statement": "Rollout", "date": None, "within_window": False},
    ]
    r = run(matrix(needs=needs, timing=signals))
    kinds = [g["kind"] for g in r["gaps"]]
    assert kinds.count("need") == 2 and "timing" in kinds
    assert r["rule"] == 6  # gaps never change the outcome


def test_result_explains_the_rule():
    r = run(matrix(needs=[]))
    assert r["rule_text"] and r["reason"]
    assert r["counts"] == {"direct": 0, "partial": 0, "none": 0, "unknown": 0}


def test_a_disputed_need_does_not_make_every_need_none():
    # Disputing the only Direct match leaves a None label, but the disputed need is
    # uncertain, not None: Qualify Further, not Do Not Pursue.
    r = run(matrix(needs=[need("N1", "Direct"), need("N2", "None")]), disputed={"N1"})
    assert (r["outcome"], r["rule"]) == (QUALIFY, 4)


def test_disputed_needs_still_count_as_verified_needs():
    r = run(matrix(needs=[need("N1", "Direct")]), disputed={"N1"})
    assert r["rule"] == 4


# ── Pursue needs the cross-check's confirmation (rubric 3, owner 2026-12-25) ────────


def confirmed_run(confirmed, m=None):
    return decide(
        m or matrix(facts=[fact("employees", "12,000 employees")]),
        source_kinds=KINDS,
        failed_stages=set(),
        confirmed=set(confirmed),
    )


def test_pursue_with_the_match_and_the_timing_confirmed():
    r = confirmed_run({"N1", "timing:0"})
    assert (r["outcome"], r["rule"]) == (PURSUE, 6)


def test_unconfirmed_direct_match_falls_to_qualify_further():
    """Live run 9ec1f60a: Pursue rested on claims the cross-check never judged."""
    r = confirmed_run({"timing:0"})
    assert (r["outcome"], r["rule"]) == (QUALIFY, 4)
    assert r["reason"] == "No Direct stated-priority match is confirmed by the cross-check."
    assert {
        "kind": "unconfirmed",
        "id": "N1",
        "text": "N1: Direct match not confirmed by the cross-check.",
    } in r["gaps"]


def test_unconfirmed_timing_falls_to_monitor():
    r = confirmed_run({"N1"})
    assert (r["outcome"], r["rule"]) == (MONITOR, 5)
    assert any(g["kind"] == "unconfirmed" and g["id"] == "timing:0" for g in r["gaps"])


def test_cross_check_down_means_no_pursue():
    assert confirmed_run(set())["outcome"] != PURSUE


def test_before_the_cross_check_runs_rule_6_is_unchanged():
    r = run(matrix(facts=[fact("employees", "12,000 employees")]))
    assert r["outcome"] == PURSUE


def test_confirmation_changes_no_other_outcome():
    monitor = matrix(timing=[])
    assert confirmed_run(set(), monitor)["rule"] == run(monitor)["rule"] == 5
    none = matrix(needs=[need(label="None")])
    assert confirmed_run(set(), none)["rule"] == run(none)["rule"] == 3


# ── what could change the outcome ────────────────────────────────────────────

SIZED = [fact("employees", "12,000 employees")]


def changes(r):
    return {(c["kind"], c["item"]): (c["outcome"], c["rule"]) for c in r["could_change"]}


def test_nothing_open_means_nothing_could_change():
    assert run(matrix(facts=SIZED))["could_change"] == []


def test_clearing_a_disputed_match_would_make_pursue():
    r = run(matrix(facts=SIZED), disputed={"N1"})
    assert r["outcome"] == QUALIFY
    assert changes(r) == {("disputed", "N1"): (PURSUE, 6)}
    c = r["could_change"][0]
    assert c["text"] == "If N1 is cleared of its dispute: Pursue (rule 6)."


def test_an_unknown_need_is_settled_both_ways():
    r = run(matrix(needs=[need("N1", "Unknown")], facts=SIZED))
    assert r["outcome"] == QUALIFY
    assert [(c["if"], c["outcome"]) for c in r["could_change"]] == [
        ("N1 (Unknown) is found Direct", PURSUE),
        ("N1 (Unknown) is found None", DO_NOT_PURSUE),
    ]


def test_a_direct_passing_mention_confirmed_as_a_priority():
    r = run(matrix(needs=[need("N1", "Direct", kind="passing_mention")], facts=SIZED))
    assert changes(r) == {("need", "N1"): (PURSUE, 6)}


def test_an_unknown_check_is_settled_both_ways():
    r = run(matrix(), kinds={"news", "principal_doc"}, failed={"search"})
    assert [(c["if"], c["outcome"]) for c in r["could_change"]] == [
        ("the size check is found clear", PURSUE),
        ("the size check is found proven", DO_NOT_PURSUE),
    ]


def test_a_missing_headcount_could_prove_the_size_deal_breaker():
    r = run(matrix())
    assert r["outcome"] == PURSUE
    assert [c["text"] for c in r["could_change"]] == [
        "If a quoted headcount is below the minimum of 100: Do Not Pursue (rule 1)."
    ]


def test_an_undated_signal_dated_in_window_would_make_pursue():
    signals = [{"statement": "Undated", "date": None, "within_window": False}]
    r = run(matrix(timing=signals, facts=SIZED))
    assert r["outcome"] == MONITOR
    assert changes(r) == {("timing", "timing:0"): (PURSUE, 6)}


def test_with_no_signal_a_new_dated_one_would_make_pursue():
    r = run(matrix(timing=[], facts=SIZED))
    assert [c["text"] for c in r["could_change"]] == [
        "If a dated timing signal inside the window is found: Pursue (rule 6)."
    ]


def test_confirming_an_unconfirmed_item_after_the_cross_check():
    r = confirmed_run({"timing:0"})
    assert r["outcome"] == QUALIFY
    assert changes(r) == {("unconfirmed", "N1"): (PURSUE, 6)}


def test_a_settled_item_counts_as_confirmed_after_the_cross_check():
    m = matrix(needs=[need("N1", "Unknown")], facts=SIZED)
    r = confirmed_run({"timing:0"}, m)
    assert ("N1 (Unknown) is found Direct", PURSUE) in [
        (c["if"], c["outcome"]) for c in r["could_change"]
    ]


def test_could_change_leaves_the_matrix_untouched():
    import copy

    m = matrix(needs=[need("N1", "Unknown")], timing=[])
    before = copy.deepcopy(m)
    run(m)
    assert m == before


# ── found in live run 9c59d500 ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "value", ["over 18,000 restaurants", "40 stores", "120 locations", "85 markets"]
)
def test_counts_of_things_are_not_headcounts(value):
    from edge.outcome import headcount

    assert headcount(value, value) is None


def test_forty_stores_never_prove_a_company_too_small():
    r = run(matrix(facts=[fact("employees", "40 stores")]))
    assert r["deal_breakers"]["size"]["status"] == "not_found" and r["outcome"] == PURSUE


def test_a_disputed_partial_need_may_still_be_found_direct():
    m = matrix(needs=[need("N1", "Partial")], facts=SIZED)
    r = run(m, disputed={"N1"})
    assert r["outcome"] == QUALIFY
    assert ("N1 (disputed, Partial) is checked and found Direct", PURSUE) in [
        (c["if"], c["outcome"]) for c in r["could_change"]
    ]


def test_open_items_name_their_subject():
    from edge.outreach import open_items

    r = run(matrix(facts=SIZED), disputed={"N1"})
    assert r["could_change"][0]["subject"] == "need N1"
    gap = next(g for g in r["gaps"] if g["kind"] == "disputed")
    assert gap["text"].endswith("N1: need N1")
    assert open_items(r)[0]["text"].endswith("(N1: need N1)")
