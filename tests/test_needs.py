"""Need matrix, timing and deal-breaker settings (decision 0012, E2 step 4). No LLM."""

from datetime import date
from types import SimpleNamespace

import pytest

from edge.needs import (
    build_need_matrix,
    make_need_retry,
    source_side,
    verified_needs,
    within_window,
)

CLIENT_DOC = (
    "The company's current strategic priorities include reducing food waste across all "
    "restaurants. It operates 18,000 restaurants worldwide. Staff turnover is a passing "
    "concern. A new supply-chain tender opens in March 2027."
)
PRINCIPAL_DOC = (
    "We provide AI demand forecasting for restaurant chains. We also run staff scheduling "
    "software. We serve clients with at least 250 employees. We do not support FedRAMP."
)
SOURCES = {"client_doc:aaa": CLIENT_DOC, "principal_doc:bbb": PRINCIPAL_DOC}
TODAY = date(2026, 12, 24)


def need(id_="N1", sentences=(1,), source="client_doc:aaa", kind="stated_priority"):
    return {
        "id": id_,
        "statement": "Reduce food waste",
        "kind": kind,
        "source_id": source,
        "sentences": list(sentences),
    }


def service(id_="S1", sentences=(1,), source="principal_doc:bbb"):
    return {
        "id": id_,
        "statement": "Demand forecasting",
        "source_id": source,
        "sentences": list(sentences),
    }


def bare(dropped):
    """Dropped entries without the cited source_id (checked in its own test)."""
    return [{k: v for k, v in d.items() if k != "source_id"} for d in dropped]


def matrix(company=None, client=None, matches=(), **kw):
    return build_need_matrix(
        company if company is not None else {"services": [service()]},
        client if client is not None else {"needs": [need()]},
        list(matches),
        SOURCES,
        today=TODAY,
        **kw,
    )


def test_source_side_follows_the_source_kind():
    assert source_side("principal_doc:x") == "principal"
    for sid in ("client_doc:x", "news:x", "web_overview:x"):
        assert source_side(sid) == "client"


def test_cited_need_and_service_get_exact_quotes_from_the_source():
    m = matrix(matches=[{"need_id": "N1", "service_id": "S1", "label": "Direct", "reason": "fits"}])
    n = m["needs"][0]
    assert n["quote"] in CLIENT_DOC and n["quote"].startswith("The company's current")
    assert n["match"]["label"] == "Direct"
    assert n["match"]["service_quote_parts"] == [
        "We provide AI demand forecasting for restaurant chains."
    ]
    assert m["counts"] == {"direct": 1, "partial": 0, "none": 0, "unknown": 0}
    assert m["stated_priorities"] == 1


@pytest.mark.parametrize(
    "item, reason",
    [
        (need(sentences=(99,)), "unknown_sentence"),
        (need(sentences=()), "unknown_sentence"),
        (need(sentences=(1, 2, 3, 4)), "too_many_sentences"),
        (need(source="client_doc:missing"), "unknown_source"),
        (need(source="principal_doc:bbb"), "wrong_side"),
        (
            {
                "id": "N1",
                "statement": "x",
                "kind": "urgent",
                "source_id": "client_doc:aaa",
                "sentences": [1],
            },
            "invalid_item",
        ),
    ],
)
def test_bad_needs_are_dropped_with_their_reason(item, reason):
    m = matrix(client={"needs": [item]})
    assert m["needs"] == []
    assert bare(m["dropped"]) == [{"item": "need", "id": "N1", "reason": reason}]


def test_service_citing_a_client_source_is_dropped():
    m = matrix(company={"services": [service(source="client_doc:aaa")]})
    assert m["services"] == []
    assert bare(m["dropped"])[0] == {"item": "service", "id": "S1", "reason": "wrong_side"}


def test_duplicate_ids_keep_the_first():
    m = matrix(client={"needs": [need(), need(sentences=(3,), kind="passing_mention")]})
    assert [n["kind"] for n in m["needs"]] == ["stated_priority"]
    assert {"item": "need", "id": "N1", "reason": "duplicate_id"} in bare(m["dropped"])


@pytest.mark.parametrize(
    "match, reason",
    [
        ({"need_id": "N9", "service_id": "S1", "label": "Direct", "reason": "r"}, "unknown_need"),
        (
            {"need_id": "N1", "service_id": "S9", "label": "Partial", "reason": "r"},
            "unknown_service",
        ),
        (
            {"need_id": "N1", "service_id": None, "label": "Direct", "reason": "r"},
            "missing_service",
        ),
        ({"need_id": "N1", "label": "Excellent", "reason": "r"}, "invalid_item"),
    ],
)
def test_bad_matches_are_dropped_and_the_need_stays_unknown(match, reason):
    m = matrix(matches=[match])
    assert bare(m["dropped"]) == [{"item": "match", "id": match["need_id"], "reason": reason}]
    assert m["needs"][0]["match"]["label"] == "Unknown"
    assert m["needs"][0]["match"]["matched_by"] == "code"
    assert m["counts"]["unknown"] == 1


def test_a_match_for_a_dropped_need_is_dropped_too():
    m = matrix(
        client={"needs": [need(sentences=(99,))]},
        matches=[{"need_id": "N1", "service_id": "S1", "label": "Direct", "reason": "r"}],
    )
    assert m["counts"] == {"direct": 0, "partial": 0, "none": 0, "unknown": 0}
    assert {"item": "match", "id": "N1", "reason": "unknown_need"} in bare(m["dropped"])


def test_only_the_first_match_per_need_counts():
    m = matrix(
        matches=[
            {"need_id": "N1", "service_id": None, "label": "None", "reason": "nothing fits"},
            {"need_id": "N1", "service_id": "S1", "label": "Direct", "reason": "r"},
        ]
    )
    assert m["needs"][0]["match"]["label"] == "None"
    assert m["needs"][0]["match"]["service_quote_parts"] == []
    assert {"item": "match", "id": "N1", "reason": "duplicate_match"} in bare(m["dropped"])


def test_none_and_unknown_labels_carry_no_service():
    m = matrix(
        matches=[{"need_id": "N1", "service_id": "S1", "label": "Unknown", "reason": "unclear"}]
    )
    assert m["needs"][0]["match"]["service_id"] is None
    assert m["needs"][0]["match"]["matched_by"] == "scorer"


@pytest.mark.parametrize(
    "value, expected",
    [
        ("2026-12-01", True),
        ("2026-06-24", True),  # the window's first day
        ("2026-06-23", False),
        ("2026-06", True),  # a month counts when any of its days is inside
        ("2026-05", False),
        ("2027-03", True),  # an upcoming dated event is a timing signal too
        (None, False),
    ],
)
def test_timing_window(value, expected):
    assert within_window(value, TODAY, 6) is expected


def test_unreadable_date_is_not_inside_the_window():
    assert within_window("March 2027", TODAY, 6) is False


def test_timing_signals_record_window_and_date_status():
    client = {
        "needs": [need()],
        "timing_signals": [
            {
                "statement": "Tender",
                "date": "2027-03",
                "source_id": "client_doc:aaa",
                "sentences": [4],
            },
            {
                "statement": "Tender",
                "date": "next spring",
                "source_id": "client_doc:aaa",
                "sentences": [4],
            },
            {"statement": "Tender", "date": None, "source_id": "client_doc:aaa", "sentences": [4]},
        ],
    }
    t = matrix(client=client, window_months=6)["timing"]
    assert t["window_months"] == 6 and t["as_of"] == "2026-12-24"
    assert [s["within_window"] for s in t["signals"]] == [True, False, False]
    assert [s["date_status"] for s in t["signals"]] == ["dated", "invalid", "undated"]
    assert t["in_window"] == 1


def test_deal_breaker_defaults_apply_when_the_principal_states_nothing():
    s = matrix(min_employees=100, unsupported_regulations=[])["deal_breaker_settings"]
    assert s["min_employees"] == {"value": 100, "source": "default"}
    assert s["unsupported_regulations"] == {"values": [], "source": "default", "applies": False}
    assert s["preferred_employees"] == {"min": 500, "max": 50000, "note": "information only"}


def test_quoted_principal_values_override_the_defaults():
    company = {
        "services": [service()],
        "limits": [
            {
                "kind": "min_employees",
                "value": "250",
                "source_id": "principal_doc:bbb",
                "sentences": [3],
            },
            {
                "kind": "unsupported_regulation",
                "value": "FedRAMP",
                "source_id": "principal_doc:bbb",
                "sentences": [4],
            },
        ],
    }
    s = matrix(company=company, min_employees=100, unsupported_regulations=["HIPAA"])[
        "deal_breaker_settings"
    ]
    assert s["min_employees"]["value"] == 250 and s["min_employees"]["source"] == "principal"
    assert s["min_employees"]["quote_parts"] == ["We serve clients with at least 250 employees."]
    assert s["unsupported_regulations"]["values"] == ["FedRAMP"]
    assert s["unsupported_regulations"]["source"] == "principal"
    assert s["unsupported_regulations"]["applies"] is True


def test_unreadable_principal_minimum_is_dropped():
    company = {
        "services": [service()],
        "limits": [
            {
                "kind": "min_employees",
                "value": "mid-size",
                "source_id": "principal_doc:bbb",
                "sentences": [3],
            }
        ],
    }
    m = matrix(company=company, min_employees=100)
    assert m["deal_breaker_settings"]["min_employees"]["source"] == "default"
    assert {"item": "limit", "id": "min_employees", "reason": "invalid_value"} in bare(m["dropped"])


def test_client_facts_are_verified():
    client = {
        "needs": [need()],
        "facts": [
            {
                "kind": "employees",
                "value": "18,000 restaurants",
                "source_id": "client_doc:aaa",
                "sentences": [2],
            },
            {
                "kind": "financial_distress",
                "value": "x",
                "source_id": "client_doc:aaa",
                "sentences": [50],
            },
        ],
    }
    m = matrix(client=client)
    assert [f["kind"] for f in m["facts"]] == ["employees"]
    assert {"item": "fact", "id": "financial_distress", "reason": "unknown_sentence"} in bare(
        m["dropped"]
    )


def test_empty_contexts_give_an_empty_matrix():
    m = build_need_matrix({}, {}, [], {}, today=TODAY)
    assert m["needs"] == [] and m["services"] == [] and bare(m["dropped"]) == []
    assert m["counts"] == {"direct": 0, "partial": 0, "none": 0, "unknown": 0}


# ── the one retry when client sources yield no verified need ─────────────────


def out(data):
    return SimpleNamespace(pydantic=None, raw=__import__("json").dumps(data))


def test_verified_needs_ignores_unverified_ones():
    assert [n.id for n in verified_needs({"needs": [need(), need("N2", (99,))]}, SOURCES)] == ["N1"]


def test_retry_asks_once_then_accepts():
    retries = []
    g = make_need_retry(lambda: SOURCES, on_retry=lambda: retries.append(1))
    first = g(out({"needs": []}))
    assert first[0] is False and "need" in first[1].lower()
    second_output = out({"needs": []})
    assert g(second_output) == (True, second_output)
    assert retries == [1]


def test_no_retry_when_a_need_verifies():
    g = make_need_retry(lambda: SOURCES)
    o = out({"needs": [need()]})
    assert g(o) == (True, o)


def test_no_retry_without_client_sources():
    g = make_need_retry(lambda: {"principal_doc:bbb": PRINCIPAL_DOC})
    o = out({"needs": []})
    assert g(o) == (True, o)


def test_unparseable_output_counts_as_no_need():
    g = make_need_retry(lambda: SOURCES)
    assert g(SimpleNamespace(pydantic=None, raw="not json"))[0] is False


def test_crewai_accepts_the_retry_guardrail():
    from crewai import Task

    t = Task(
        description="d",
        expected_output="e",
        guardrail=make_need_retry(lambda: {}),
        guardrail_max_retries=1,
    )
    assert t.guardrail_max_retries == 1


def test_dropped_items_keep_the_source_they_cited():
    m = matrix(client={"needs": [need(source="web_company_size_and_scale")]})
    assert m["dropped"] == [
        {
            "item": "need",
            "id": "N1",
            "reason": "unknown_source",
            "source_id": "web_company_size_and_scale",
        }
    ]


def test_a_date_found_in_the_cited_text_is_marked_as_read_from_the_source():
    sources = SOURCES | {"news:n": "Acme opens a plant | published 2026-12-19 | Example News"}
    client = {
        "needs": [need()],
        "timing_signals": [
            {"statement": "Plant", "date": "2026-12-19", "source_id": "news:n", "sentences": [1]},
            {"statement": "Plant", "date": "2026-12", "source_id": "news:n", "sentences": [1]},
            {
                "statement": "Tender",
                "date": "2027-03",
                "source_id": "client_doc:aaa",
                "sentences": [4],
            },
        ],
    }
    m = build_need_matrix({}, client, [], sources, today=TODAY)
    assert [s["date_read_by"] for s in m["timing"]["signals"]] == ["source", "source", "agent"]


def test_a_bare_source_kind_is_resolved_when_the_run_has_one_source_of_it():
    sources = SOURCES | {"web_company_size_and_scale:abc": "It employs 150,000 people."}
    fact = {
        "kind": "employees",
        "value": "150,000",
        "source_id": "web_company_size_and_scale",
        "sentences": [1],
    }
    m = build_need_matrix({}, {"facts": [fact]}, [], sources, today=TODAY)
    assert m["facts"][0]["source_id"] == "web_company_size_and_scale:abc"
    assert m["facts"][0]["cited_as"] == "web_company_size_and_scale"
    assert m["facts"][0]["quote"] == "It employs 150,000 people."


def test_a_bare_source_kind_with_several_sources_stays_unknown():
    sources = SOURCES | {"news:a": "One.", "news:b": "Two."}
    fact = {"kind": "employees", "value": "x", "source_id": "news", "sentences": [1]}
    m = build_need_matrix({}, {"facts": [fact]}, [], sources, today=TODAY)
    assert bare(m["dropped"]) == [{"item": "fact", "id": "employees", "reason": "unknown_source"}]


def test_evidence_summary_counts_every_cited_item():
    from edge.needs import evidence_summary

    client = {"needs": [need(), need("N2", (99,))]}
    m = matrix(client=client)
    e = evidence_summary(m)
    assert (e["verified"], e["dropped"], e["total"]) == (2, 1, 3)  # 1 service + 1 need
    assert e["failure_rate"] == round(1 / 3, 4)
    assert evidence_summary({})["failure_rate"] is None


# ── what is not a need (owner, 2026-12-26, live run 51beccdd) ───────────────

# N1 and N2 of that run, as the Synthesizer cited them: a result already achieved, and
# legal and tax wording from standard supplier terms. Both were listed as stated priorities.
JOLLIBEE_N1 = (
    "See how Jollibee achieved an 88% procurement efficiency gain using low-code automation "
    "to improve compliance, agility, and user experience."
)
JOLLIBEE_N2 = (
    "Payments to Supplier may be subject to withholding taxes as required by applicable laws, "
    "which the Buyer may withhold in accordance with the applicable laws."
)


@pytest.mark.parametrize(
    "quote,why",
    [
        (JOLLIBEE_N1, "a result already achieved"),
        (JOLLIBEE_N2, "legal, tax or supplier terms"),
        ("Our priority is cutting waste.", None),
        ("We reduced costs by 5% last year and now plan to cut waste further.", None),
        ("The company aims to open 300 stores in Europe by 2027.", None),
        # Owner, 2026-12-26 (live run 565270c5): a stated or launched plan is a need; a past
        # opening or launch alone is not.
        ("The chain launches its U.S. expansion strategy with its first franchised store.", None),
        ("Upcoming store openings will strengthen the chain's presence in North America.", None),
        ("The company launched a strategy to double its stores by 2028.", None),
        ("The company opened its first store in Toronto.", "a result already achieved"),
        ("The chain launched a new chicken sandwich in March.", "a result already achieved"),
    ],
)
def test_not_a_need(quote, why):
    from edge.needs import not_a_need

    assert not_a_need(quote) == why


def test_achieved_results_and_legal_terms_are_dropped_from_the_matrix():
    sources = {
        "web_technology_environment:t": JOLLIBEE_N1,
        "web_enterprise_procurement_context:p": JOLLIBEE_N2,
        "principal_doc:bbb": PRINCIPAL_DOC,
    }
    client = {
        "needs": [
            {"id": "N1", "statement": "Achieve procurement efficiency gains",
             "kind": "stated_priority", "source_id": "web_technology_environment:t", "sentences": [1]},
            {"id": "N2", "statement": "Withhold payments to suppliers",
             "kind": "stated_priority", "source_id": "web_enterprise_procurement_context:p", "sentences": [1]},
        ]
    }  # fmt: skip
    m = build_need_matrix({}, client, [], sources, today=date(2026, 12, 26), window_months=6)
    assert m["needs"] == []
    assert [(d["id"], d["reason"]) for d in m["dropped"] if d["item"] == "need"] == [
        ("N1", "not_a_need: a result already achieved"),
        ("N2", "not_a_need: legal, tax or supplier terms"),
    ]


def test_label_needs_labels_only_the_new_needs_and_keeps_none():
    from edge.needs import label_needs

    m = {
        "services": [{"id": "S1", "statement": "Forecasting", "quote_parts": ["We forecast."]}],
        "needs": [
            {"id": "N1", "statement": "Cut waste", "kind": "stated_priority",
             "match": {"label": "Partial", "service_id": "S1", "matched_by": "scorer"}},
            {"id": "N2", "statement": "Replace ordering", "kind": "stated_priority",
             "match": {"label": "Unknown", "service_id": None, "matched_by": "code"}},
            {"id": "N3", "statement": "Open in Spain", "kind": "stated_priority",
             "match": {"label": "Unknown", "service_id": None, "matched_by": "code"}},
        ],
        "dropped": [],
    }  # fmt: skip
    raw = [
        {"need_id": "N1", "service_id": None, "label": "None", "reason": "not asked"},
        {"need_id": "N2", "service_id": None, "label": "None", "reason": "nothing fits"},
        {"need_id": "N3", "service_id": "S9", "label": "Direct", "reason": "bad id"},
    ]
    out = label_needs(m, ["N2", "N3"], raw)
    by_id = {n["id"]: n["match"] for n in out["needs"]}
    assert by_id["N1"]["label"] == "Partial"  # not one of the new needs: untouched
    assert (by_id["N2"]["label"], by_id["N2"]["matched_by"]) == ("None", "scorer")
    assert (by_id["N3"]["label"], by_id["N3"]["matched_by"]) == ("Unknown", "code")
    assert out["counts"] == {"direct": 0, "partial": 1, "none": 1, "unknown": 1}
    assert {"item": "match", "id": "N3", "reason": "unknown_service"} in out["dropped"]
    assert m["needs"][1]["match"]["label"] == "Unknown"  # the input is not changed
