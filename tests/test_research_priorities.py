"""The Researcher's "priorities" item (owner, 2026-12-26, after live run 51beccdd): when no
need has an undisputed Direct match on a stated priority, or no need is verified, it looks
for the company's own stated priorities, plans or problems on fetched pages. Scripted model
and fake tools: no network."""

import pytest

from edge.outcome import decide
from edge.research import (
    CHECK_NODE,
    CONFIRMED,
    NOT_FOUND,
    RESERVE_AFTER,
    Caps,
    added_items,
    apply_findings,
    eligible_items,
)
from tests.test_research import (
    CLIENT_DOC,
    ORG,
    PUBLIC,
    TODAY,
    URL,
    FakeBudget,
    FakeWeb,
    ScriptedAsk,
    _matrix,
    _step,
    read,
    researcher,
    search,
)

QUESTION = f"What current business priorities, plans or problems has {ORG} publicly stated?"
PRIORITIES = {"id": "priorities", "kind": "priorities", "channel": "web", "question": QUESTION, "about": ""}  # fmt: skip
PAGE = (
    "Korvessa Foods, the Lisbon restaurant group, plans to replace its kitchen ordering "
    "system in 2027. It also wants to cut food waste in its kitchens. It aims to open ten "
    "restaurants in Spain. Other news follows."
)
# N1 and N2 of live run 51beccdd (Jollibee), with the company renamed: a result already
# achieved, and legal and tax wording from supplier terms.
ACHIEVED = (
    "See how Korvessa Foods achieved an 88% procurement efficiency gain using low-code "
    "automation to improve compliance, agility, and user experience."
)
LEGAL = (
    "Payments to Supplier may be subject to withholding taxes as required by applicable "
    "laws, which the Buyer may withhold in accordance with the applicable laws."
)
KINDS = {"client_doc", "principal_doc"}


@pytest.fixture
def run(repo):
    run_id = repo.create_run(ORG)
    repo.add_source(run_id, "client_doc:c", "client_doc", CLIENT_DOC)
    repo.add_source(run_id, "web_company_overview:o", "web_company_overview", PUBLIC)
    return run_id


def turns():
    return [
        search("priorities", "support", f"{ORG} strategy priorities 2027"),
        search("priorities", "outdated", f"{ORG} plan cancelled"),
        read("priorities"),
    ]


def found(*needs, anchor="Lisbon"):
    return {
        "answer": "confirmed",
        "needs": [{"statement": s, "sentences": n} for s, n in needs],
        "identity_sentence": 1,
        "identity_anchor": anchor,
    }


# ── eligibility ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "label,kind,disputed,eligible",
    [
        ("Partial", "stated_priority", set(), True),
        ("None", "stated_priority", set(), True),
        ("Direct", "passing_mention", set(), True),
        ("Direct", "stated_priority", {"N1"}, True),
        ("Direct", "stated_priority", set(), False),
    ],
)
def test_priorities_is_eligible_without_an_undisputed_direct_stated_priority(
    label, kind, disputed, eligible
):
    m = _matrix(label)
    m["needs"][0]["kind"] = kind
    o = decide(m, KINDS, set(), disputed=disputed, confirmed={"N1"})
    items = {i["id"]: i for i in eligible_items(o, m, ORG, TODAY)}
    assert ("priorities" in items) is eligible
    if eligible:
        assert items["priorities"]["question"] == QUESTION
        assert items["priorities"]["channel"] == "web"


def test_priorities_is_eligible_when_no_need_is_verified():
    m = _matrix("Direct") | {"needs": []}
    o = decide(m, KINDS, set(), confirmed=set())
    assert o["outcome"] == "Insufficient Evidence"
    assert "priorities" in {i["id"] for i in eligible_items(o, m, ORG, TODAY)}


def test_priorities_is_not_eligible_when_a_deal_breaker_is_proven():
    # Rule 1 decides whatever the needs are, so new needs could not change the outcome.
    m = _matrix("Partial")
    m["facts"] = [
        {"kind": "financial_distress", "value": "Filed for bankruptcy", "date": "2026-11-02",
         "source_id": "news:n", "quote": "Korvessa Foods filed for bankruptcy on 2026-11-02."}
    ]  # fmt: skip
    o = decide(m, KINDS | {"news"}, set(), confirmed=set())
    assert o["rule"] == 1
    assert "priorities" not in {i["id"] for i in eligible_items(o, m, ORG, TODAY)}


# ── the loop ─────────────────────────────────────────────────────────────────


def test_the_second_priorities_search_looks_for_outdated_plans_not_oppose(repo, run):
    web = FakeWeb(repo, run)
    t = [
        search("priorities", "support", f"{ORG} priorities"),
        search("priorities", "oppose", f"{ORG} priorities denied"),
        search("priorities", "outdated", f"{ORG} plan cancelled"),
    ]
    final = researcher(repo, run, ScriptedAsk(t), web).run([PRIORITIES])
    assert final["steps"][1]["rejected"] == "direction must be support or outdated"
    assert final["steps"][2]["status"] == "done" and final["steps"][2]["direction"] == "outdated"
    assert final["items"][0]["searches"] == {"support": 1, "outdated": 1}


def test_a_priorities_finding_needs_the_outdated_search(repo, run):
    web = FakeWeb(repo, run, pages={URL: {"text": PAGE}})
    t = [search("priorities", "support", f"{ORG} priorities"), read("priorities")]
    ask = ScriptedAsk(t, [found(("Replace the kitchen ordering system", [1]))])
    [item] = researcher(repo, run, ask, web).run([PRIORITIES])["items"]
    assert item["status"] == NOT_FOUND and "no outdated search" in item["note"]


def test_at_most_two_needs_are_taken_from_the_fetched_page_with_exact_quotes(repo, run):
    web = FakeWeb(repo, run, pages={URL: {"text": PAGE}})
    reply = found(
        ("Replace the kitchen ordering system", [1]),
        ("Cut food waste in its kitchens", [2]),
        ("Open ten restaurants in Spain", [3]),
    )
    [item] = researcher(repo, run, ScriptedAsk(turns(), [reply]), web).run([PRIORITIES])["items"]
    assert item["status"] == CONFIRMED
    needs = item["finding"]["needs"]
    assert [n["statement"] for n in needs] == [
        "Replace the kitchen ordering system",
        "Cut food waste in its kitchens",
    ]
    assert needs[0]["quote"] == (
        "Korvessa Foods, the Lisbon restaurant group, plans to replace its kitchen ordering "
        "system in 2027."
    )
    assert needs[1]["quote"] == "It also wants to cut food waste in its kitchens."
    assert item["finding"]["source_id"].startswith("research_page:")
    assert "Lisbon" in item["finding"]["company_check"]


def test_a_need_whose_citation_fails_is_dropped(repo, run):
    web = FakeWeb(repo, run, pages={URL: {"text": PAGE}})
    reply = found(("Replace the kitchen ordering system", [1]), ("Invented", [9]))
    [item] = researcher(repo, run, ScriptedAsk(turns(), [reply]), web).run([PRIORITIES])["items"]
    assert [n["statement"] for n in item["finding"]["needs"]] == [
        "Replace the kitchen ordering system"
    ]


def test_achieved_results_and_legal_terms_are_not_needs(repo, run):
    page = f"{ACHIEVED} {LEGAL} Korvessa Foods is based in Lisbon."
    web = FakeWeb(repo, run, pages={URL: {"text": page}})
    reply = found(("Procurement efficiency gains", [1]), ("Withhold supplier payments", [2]))
    final = researcher(repo, run, ScriptedAsk(turns(), [reply]), web).run([PRIORITIES])
    assert final["items"][0]["status"] == NOT_FOUND
    reason = final["steps"][2]["check"]["reason"]
    assert "a result already achieved" in reason and "legal, tax or supplier terms" in reason


def test_a_page_about_another_company_gives_no_need(repo, run):
    page = "Korvessa Foods of Ohio, a feed mill, plans to replace its ordering system. More."
    web = FakeWeb(repo, run, pages={URL: {"text": page}})
    reply = found(("Replace the ordering system", [1]), anchor="Ohio")
    final = researcher(repo, run, ScriptedAsk(turns(), [reply]), web).run([PRIORITIES])
    assert final["items"][0]["status"] == NOT_FOUND
    assert "company check failed" in final["steps"][2]["check"]["reason"]


def test_priorities_come_only_from_fetched_pages(repo, run):
    from edge.sources import register_sources

    [doc] = register_sources("principal_doc", [PAGE], run, repo)
    r = researcher(repo, run, ScriptedAsk(), FakeWeb(repo, run))
    reply = found(("Replace the kitchen ordering system", [1]))
    f = r.verify(PRIORITIES, reply, {"item": "priorities", "url": URL, "sources": [doc]})
    assert f["answer"] == NOT_FOUND and "fetched page" in f["reason"]


def test_no_priorities_prompt_names_the_seller_its_services_or_the_outcome(repo, run):
    seen = []
    inner = ScriptedAsk(turns(), [found(("Replace the kitchen ordering system", [1]))])

    def ask(node, system, user):
        seen.append(system + "\n" + user)
        return inner(node, system, user)

    web = FakeWeb(repo, run, pages={URL: {"text": PAGE}})
    researcher(repo, run, ask, web).run([PRIORITIES])
    assert any(CHECK_NODE == n for n, _ in inner.calls)
    text = "\n".join(seen)
    for word in ("seller", "Seller", "principal", "service", "Forecasting", "lead",
                 "Pursue", "Monitor", "Qualify", "Insufficient", "outcome"):  # fmt: skip
        assert word not in text, word


# ── merging and the pipeline step ────────────────────────────────────────────


def _finding(*statements, source="research_page:x"):
    return {
        "answer": CONFIRMED,
        "source_id": source,
        "sentences": [1],
        "quote": "q0",
        "quote_parts": ["q0"],
        "url": URL,
        "company_check": "c",
        "needs": [
            {"statement": s, "sentences": [i + 1], "quote": f"q{i}", "quote_parts": [f"q{i}"]}
            for i, s in enumerate(statements)
        ],
    }


def test_found_needs_are_added_unlabelled_for_the_scorer():
    m = _matrix("Partial")
    item = {"id": "priorities", "kind": "priorities", "status": CONFIRMED,
            "finding": _finding("Replace ordering"), "extra_findings": [_finding("Cut waste", "Third")]}  # fmt: skip
    merged, added = apply_findings(m, [item], TODAY, 6)
    assert added == [
        {"item": "priorities", "what": "need:N2"},
        {"item": "priorities", "what": "need:N3"},
    ]  # at most two, across both pages
    n2 = merged["needs"][1]
    assert (n2["id"], n2["kind"], n2["found_by"], n2["url"]) == (
        "N2", "stated_priority", "researcher", URL,
    )  # fmt: skip
    assert n2["match"]["label"] == "Unknown" and n2["match"]["matched_by"] == "code"
    assert merged["counts"]["unknown"] == 2 and merged["stated_priorities"] == 3
    assert added_items(added) == {"N2", "N3"}
    assert len(m["needs"]) == 1  # the input is not changed


def test_research_step_keeps_room_for_the_scorer_call(repo, run):
    margin = FakeBudget().config.safety_margin
    just_enough_before = Caps().llm_calls + RESERVE_AFTER + margin
    artifact, _ = _step(repo, run, budget=FakeBudget(left=just_enough_before))
    assert artifact["status"] == "skipped" and "Scorer" in artifact["reason"]


def test_the_check_prompt_states_the_need_rules(repo, run):
    web = FakeWeb(repo, run, pages={URL: {"text": PAGE}})
    ask = ScriptedAsk(turns(), [found(("Replace the kitchen ordering system", [1]))])
    researcher(repo, run, ask, web).run([PRIORITIES])
    [check] = [u for n, u in ask.calls if n == CHECK_NODE]
    assert QUESTION in check and "at most 2" in check
    for phrase in ("already achieved", "legal or tax wording", "supplier or contract terms",
                   "finished, cancelled or out of date", "never infer"):  # fmt: skip
        assert phrase in check, phrase
