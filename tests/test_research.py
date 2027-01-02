"""The Researcher (decision 0014), with a scripted model and fake tools: no network."""

import json
from datetime import date

import pytest

from edge.outcome import decide
from edge.research import (
    CHECK_NODE,
    CONFIRMED,
    NOT_FOUND,
    REFUTED,
    Caps,
    Researcher,
    Tools,
    apply_findings,
    company_check,
    copies_client_text,
    eligible_items,
    research_step,
)
from edge.search import published_date
from edge.sources import register_sources

TODAY = date(2026, 12, 26)
ORG = "Korvessa Foods"
CLIENT_DOC = "We plan to replace our ageing kitchen ordering system across all our sites next year."
PUBLIC = "Korvessa Foods is a restaurant group based in Lisbon, Portugal."
PAGE = (
    "Korvessa Foods, the Lisbon restaurant group, opened a tender for kitchen software on "
    "2026-11-02. Bids close in January. Other news follows."
)
OTHER_PAGE = "Korvessa Foods of Ohio, a feed mill, opened a tender on 2026-11-02. More text."
URL = "https://news.example.com/korvessa-tender"
URL2 = "https://press.example.org/item"


# ── fakes ────────────────────────────────────────────────────────────────────


class ScriptedAsk:
    """The model: the plan first, then the scripted turns (finish when they run out);
    checks answered from their own list."""

    def __init__(self, turns=(), checks=(), plan=None):
        self.turns, self.checks = list(turns), list(checks)
        self.plan = plan or {"plan": []}
        self.calls: list[tuple[str, str]] = []

    def __call__(self, node, system, user):
        self.calls.append((node, user))
        if node == CHECK_NODE:
            return json.dumps(self.checks.pop(0) if self.checks else {"answer": "not_found"})
        if len([c for c in self.calls if c[0] != CHECK_NODE]) == 1:
            return json.dumps(self.plan)
        return json.dumps(
            self.turns.pop(0) if self.turns else {"action": "finish", "reason": "done"}
        )


class FakeWeb:
    def __init__(self, repo, run_id, results=None, pages=None, docs=None):
        self.repo, self.run_id = repo, run_id
        default = [{"link": URL, "title": "Tender", "date": "Nov 2, 2026"}]
        self.results = default if results is None else results
        self.pages = pages if pages is not None else {URL: {"text": PAGE}}
        self.docs = docs or []
        self.searched: list[tuple[str, str]] = []
        self.read: list[str] = []

    def tools(self) -> Tools:
        return Tools(
            search=self.search,
            read_page=self.read_page,
            read_docs=lambda q: register_sources(
                "principal_doc", self.docs, self.run_id, self.repo
            ),
            store_page=lambda t: register_sources("research_page", [t], self.run_id, self.repo)[0],
        )

    def search(self, query, kind, num):
        self.searched.append((query, kind))
        return {
            "organic" if kind == "search" else "news": self.results,
            "_fetched_at": "2026-12-26T00:00:00+00:00",
        }

    def read_page(self, url):
        self.read.append(url)
        return self.pages[url]


def search(item, direction, query, kind="search"):
    return {
        "action": "search",
        "item": item,
        "direction": direction,
        "kind": kind,
        "query": query,
        "reason": "r",
    }


def read(item, url=URL):
    return {"action": "read_page", "item": item, "url": url, "reason": "r"}


TIMING_ITEM = {
    "id": "timing",
    "kind": "timing",
    "channel": "web",
    "question": f"Has {ORG} announced a dated project on or after 2026-06-26?",
    "about": "",
}
CONFIRM_TIMING = {
    "answer": "confirmed",
    "sentences": [1],
    "value": "Opened a tender for kitchen software",
    "event_date": "2026-11-02",
    "identity_sentence": 1,
    "identity_anchor": "Lisbon",
}


@pytest.fixture
def run(repo):
    run_id = repo.create_run(ORG)
    repo.add_source(run_id, "client_doc:c", "client_doc", CLIENT_DOC)
    repo.add_source(run_id, "web_company_overview:o", "web_company_overview", PUBLIC)
    return run_id


def researcher(repo, run_id, ask, web, caps=None, clock=None):
    sources = repo.list_sources(run_id)
    return Researcher(
        ask,
        web.tools(),
        lambda: repo.list_sources(run_id),
        ORG,
        client_texts=[CLIENT_DOC],
        public_texts=[t for s, t in sources.items() if s.startswith("web_")],
        today=TODAY,
        window_months=6,
        caps=caps,
        monotonic=clock or (lambda: 0.0),
    )


def full_timing_turns():
    return [
        search("timing", "support", f'"{ORG}" tender 2026'),
        search("timing", "oppose", f'"{ORG}" tender cancelled'),
        read("timing"),
    ]


# ── a full loop ──────────────────────────────────────────────────────────────


def test_supporting_and_opposing_searches_then_a_read_confirm_a_dated_signal(repo, run):
    ask = ScriptedAsk(
        full_timing_turns(),
        [CONFIRM_TIMING],
        plan={"plan": [{"item": "timing", "why": "w", "queries": ["q"]}]},
    )
    web = FakeWeb(repo, run)
    final = researcher(repo, run, ask, web).run([TIMING_ITEM])
    [item] = final["items"]
    assert item["status"] == CONFIRMED
    f = item["finding"]
    assert f["date"] == "2026-11-02" and f["date_source"].startswith("event date")
    assert f["quote"].startswith("Korvessa Foods, the Lisbon restaurant group")
    assert final["plan"][0]["item"] == "timing"
    assert [s["action"] for s in final["steps"]] == ["search", "search", "read_page", "finish"]
    assert final["finished"].startswith("the Researcher finished")
    # one plan, four turns, one check: never more than the cap of 10
    assert len(ask.calls) == 6 and sum(n == CHECK_NODE for n, _ in ask.calls) == 1


def test_the_agent_never_sees_the_outcome_or_client_documents(repo, run):
    ask = ScriptedAsk(full_timing_turns(), [CONFIRM_TIMING])
    researcher(repo, run, ask, FakeWeb(repo, run)).run([TIMING_ITEM])
    prompts = " ".join(u for _, u in ask.calls)
    for word in ("Pursue", "Monitor", "Qualify", "outcome", "ageing kitchen ordering"):
        assert word not in prompts


def test_a_finding_without_an_opposing_search_does_not_count(repo, run):
    turns = [search("timing", "support", f'"{ORG}" tender 2026'), read("timing")]
    final = researcher(repo, run, ScriptedAsk(turns, [CONFIRM_TIMING]), FakeWeb(repo, run)).run(
        [TIMING_ITEM]
    )
    [item] = final["items"]
    assert item["status"] == NOT_FOUND and "no oppose search" in item["note"]
    assert item["finding"] is None and item["held_back"]["answer"] == CONFIRMED


# ── guards: rejected actions still use up their turn ─────────────────────────


def test_a_duplicate_query_is_rejected_and_counts_as_a_turn(repo, run):
    q = f'"{ORG}" tender'
    turns = [search("timing", "support", q), search("timing", "oppose", q.upper())]
    final = researcher(repo, run, ScriptedAsk(turns), FakeWeb(repo, run)).run([TIMING_ITEM])
    assert final["steps"][1]["rejected"] == "duplicate query"
    assert final["turns"] >= 2 and final["searches"] == 1


@pytest.mark.parametrize(
    "query,why",
    [
        ("kitchen tender 2026", "the query does not contain the company's name"),
        (f"{ORG} replace our ageing kitchen ordering system", "the query copies a client document"),
    ],
)
def test_queries_without_the_name_or_copying_a_client_document_are_rejected(repo, run, query, why):
    web = FakeWeb(repo, run)
    final = researcher(repo, run, ScriptedAsk([search("timing", "support", query)]), web).run(
        [TIMING_ITEM]
    )
    assert final["steps"][0]["rejected"] == why and web.searched == []


def test_only_urls_a_search_returned_may_be_read(repo, run):
    web = FakeWeb(repo, run)
    final = researcher(repo, run, ScriptedAsk([read("timing", "https://evil.example/x")]), web).run(
        [TIMING_ITEM]
    )
    assert final["steps"][0]["rejected"] == "the URL was not returned by a search in this run"
    assert web.read == []


def test_finish_is_refused_while_an_item_is_untried_and_budget_remains(repo, run):
    ask = ScriptedAsk([{"action": "finish", "reason": "lazy"}] * 2)
    final = researcher(repo, run, ask, FakeWeb(repo, run)).run([TIMING_ITEM])
    assert final["steps"][0]["rejected"].startswith("untried item(s) timing")
    # the next turn is told which item is untried
    assert "Untried items you should work on next: timing" in ask.calls[2][1]
    # refused actions use turns but are not empty steps: finish is refused until the last
    # turn, when no budget is left
    assert [st.get("status") for st in final["steps"]] == ["rejected"] * 6 + ["done"]
    assert final["turns"] == 7
    assert final["items"][0]["status"] == "not_tried"


def test_a_refused_action_neither_counts_as_empty_nor_resets_the_count(repo, run):
    q = f"{ORG} tender"
    turns = [
        search("timing", "support", q),
        search("timing", "oppose", q),
        search("timing", "oppose", f"{q} cancelled"),
    ]
    final = researcher(repo, run, ScriptedAsk(turns), FakeWeb(repo, run, results=[])).run(
        [TIMING_ITEM]
    )
    assert [st.get("rejected") for st in final["steps"]] == [None, "duplicate query", None]
    assert final["finished"] == "2 steps in a row found nothing new"


def test_a_seller_item_cannot_be_searched_on_the_web(repo, run):
    item = {
        "id": "R1",
        "kind": "requirement",
        "channel": "seller_docs",
        "question": "q",
        "about": "ISO 22000",
    }
    final = researcher(
        repo, run, ScriptedAsk([search("R1", "support", f"{ORG} ISO 22000")]), FakeWeb(repo, run)
    ).run([item])
    assert final["steps"][0]["rejected"].startswith("a seller-document item")


def test_at_most_two_items_and_four_searches(repo, run):
    items = [
        dict(TIMING_ITEM),
        {**TIMING_ITEM, "id": "size", "kind": "size"},
        {**TIMING_ITEM, "id": "distress", "kind": "distress"},
    ]
    web = FakeWeb(repo, run, results=[])
    turns = [
        search("timing", "support", f"{ORG} a"),
        search("size", "support", f"{ORG} b"),
        search("distress", "support", f"{ORG} c"),  # a third item
    ]
    final = researcher(repo, run, ScriptedAsk(turns), web, caps=Caps(empty_steps=9)).run(items)
    assert final["steps"][2]["rejected"] == "item limit (2) reached"
    turns = [search("timing", d, f"{ORG} q{i}") for i, d in enumerate(["support", "oppose"] * 3)]
    final = researcher(repo, run, ScriptedAsk(turns), web, caps=Caps(empty_steps=9)).run(
        [TIMING_ITEM]
    )
    assert final["searches"] == 4 and final["steps"][4]["rejected"] == "search limit (4) reached"


def test_the_turn_and_time_limits_stop_the_loop(repo, run):
    turns = [search("timing", "support", f"{ORG} q{i}") for i in range(9)]
    ask = ScriptedAsk(turns)
    final = researcher(
        repo, run, ask, FakeWeb(repo, run, results=[]), caps=Caps(empty_steps=99, searches=99)
    ).run([TIMING_ITEM])
    assert final["turns"] == 7 and final["finished"] == "turn limit (7) reached"
    assert len(ask.calls) <= Caps().llm_calls
    ticks = iter([0.0, 0.0, 500.0, 500.0, 500.0])
    final = researcher(
        repo,
        run,
        ScriptedAsk(turns),
        FakeWeb(repo, run, results=[]),
        clock=lambda: next(ticks, 500.0),
    ).run([TIMING_ITEM])
    assert final["finished"] == "time limit (180 s) reached"


# ── code checks of a finding ─────────────────────────────────────────────────


def test_a_page_about_another_company_does_not_count(repo, run):
    web = FakeWeb(repo, run, pages={URL: {"text": OTHER_PAGE}})
    check = {**CONFIRM_TIMING, "identity_anchor": "Ohio"}
    final = researcher(repo, run, ScriptedAsk(full_timing_turns(), [check]), web).run([TIMING_ITEM])
    assert final["items"][0]["status"] == NOT_FOUND
    assert "company check failed" in final["steps"][2]["check"]["reason"]
    # Saved as its own field, so the live activity never reads it from the reason.
    assert final["steps"][2]["names_company"] is (ORG.casefold() in OTHER_PAGE.casefold())
    assert final["steps"][2]["item_kind"] == "timing"


def test_a_page_that_never_names_the_company_says_so_in_its_own_field(repo, run):
    web = FakeWeb(repo, run, pages={URL: {"text": "Another firm opened a site in May 2026."}})
    check = {**CONFIRM_TIMING, "sentences": [1], "identity_sentence": 1}
    final = researcher(repo, run, ScriptedAsk(full_timing_turns(), [check]), web).run([TIMING_ITEM])
    page = next(s for s in final["steps"] if s["action"] == "read_page" and s.get("check"))
    assert page["check"]["answer"] == NOT_FOUND
    assert page.get("names_company") is (ORG.casefold() in str(page.get("title")).casefold())


def test_company_check_rules():
    assert company_check(ORG, "https://korvessafoods.com/n", f"{ORG} opened a site.", "", [])[0]
    assert company_check(ORG, URL2, f"{ORG}, the Lisbon group.", "Lisbon", [PUBLIC])[0]
    assert not company_check(ORG, URL2, f"{ORG}, the Lisbon group.", "Lisbon", [])[0]
    assert not company_check(ORG, URL2, "Another firm in Lisbon.", "Lisbon", [PUBLIC])[0]


def test_an_undated_page_cannot_confirm_timing_but_a_publish_date_can(repo, run):
    undated = {**CONFIRM_TIMING, "event_date": None}
    web = FakeWeb(repo, run, results=[{"link": URL, "title": "t"}], pages={URL: {"text": PAGE}})
    final = researcher(repo, run, ScriptedAsk(full_timing_turns(), [undated]), web).run(
        [TIMING_ITEM]
    )
    assert final["items"][0]["status"] == NOT_FOUND
    assert "undated" in final["steps"][2]["check"]["reason"]
    web = FakeWeb(
        repo,
        run,
        pages={URL: {"text": PAGE, "published": "2026-11-03", "published_from": "page metadata"}},
    )
    final = researcher(repo, run, ScriptedAsk(full_timing_turns(), [undated]), web).run(
        [TIMING_ITEM]
    )
    f = final["items"][0]["finding"]
    assert f["date"] == "2026-11-03" and f["date_source"] == "publish date (page metadata)"


def test_an_event_date_the_quote_does_not_state_makes_the_item_undated(repo, run):
    # The checker says 2026-12-01; the quote says 2026-11-02. Not verified: undated, even
    # though a publish date is at hand (independent review, 2026-12-26).
    wrong = {**CONFIRM_TIMING, "event_date": "2026-12-01"}
    web = FakeWeb(
        repo,
        run,
        pages={URL: {"text": PAGE, "published": "2026-11-03", "published_from": "page metadata"}},
    )
    final = researcher(repo, run, ScriptedAsk(full_timing_turns(), [wrong]), web).run([TIMING_ITEM])
    assert final["items"][0]["status"] == NOT_FOUND
    assert "not stated in the quote" in final["steps"][2]["check"]["reason"]


@pytest.mark.parametrize(
    "page,event,expected",
    [
        ("Korvessa Foods, the Lisbon group, opened a tender on Nov 2, 2026. More.", "2 November 2026", "2026-11-02"),
        ("Korvessa Foods, the Lisbon group, opened a tender on 5 December 2026. More.", "Dec 5, 2026", "2026-12-05"),
        ("Korvessa Foods, the Lisbon group, opened a tender in November 2026. More.", "November 2026", "2026-11"),
        ("Korvessa Foods, the Lisbon group, opened a tender on 2026-11-02. More.", "2026-11-02", "2026-11-02"),
    ],
)  # fmt: skip
def test_event_dates_in_normal_formats_are_verified_against_the_quote(
    repo, run, page, event, expected
):
    check = {**CONFIRM_TIMING, "event_date": event}
    web = FakeWeb(repo, run, pages={URL: {"text": page}})
    final = researcher(repo, run, ScriptedAsk(full_timing_turns(), [check]), web).run([TIMING_ITEM])
    f = final["items"][0]["finding"]
    assert f and f["date"] == expected and f["date_source"].startswith("event date")


def test_the_publish_date_is_not_used_when_the_quote_names_an_older_date(repo, run):
    old = "Korvessa Foods, the Lisbon group, opened a tender on 5 March 2021. More."
    check = {**CONFIRM_TIMING, "event_date": None}
    web = FakeWeb(
        repo,
        run,
        pages={URL: {"text": old, "published": "2026-11-03", "published_from": "page metadata"}},
    )
    final = researcher(repo, run, ScriptedAsk(full_timing_turns(), [check]), web).run([TIMING_ITEM])
    assert final["items"][0]["status"] == NOT_FOUND
    assert "before the window" in final["steps"][2]["check"]["reason"]


def test_dates_in_finds_normal_formats():
    from edge.dates import dates_in, normal_date

    text = "On 5 March 2021, then March 2022, Nov 2, 2026 and 2026-11-03; also 4th July 2025."
    assert dates_in(text) == ["2021-03-05", "2022-03", "2026-11-02", "2026-11-03", "2025-07-04"]
    assert normal_date("Sept 9, 2026") == "2026-09-09" and normal_date("soon") is None


def test_publish_dates_never_use_a_modified_date():
    body = {
        "jsonld": {
            "@graph": [{"dateModified": "2026-12-20"}, {"datePublished": "2026-10-01T08:00"}]
        }
    }
    assert published_date(body) == ("2026-10-01", "structured data")
    assert published_date({"metadata": {"article:modified_time": "2026-12-20"}}) == (None, None)
    assert published_date({"metadata": {"Article:Published_Time": "2026-09-09"}}) == (
        "2026-09-09",
        "page metadata",
    )


def test_copy_check_needs_six_words_in_a_row():
    assert copies_client_text("x replace our ageing kitchen ordering system", [CLIENT_DOC])
    assert not copies_client_text("ageing kitchen ordering system replace", [CLIENT_DOC])


def test_a_seller_credential_must_name_the_exact_standard(repo, run):
    item = {
        "id": "R1",
        "kind": "requirement",
        "channel": "seller_docs",
        "question": "q",
        "about": "ISO 22000",
    }
    docs = ["We hold ISO 27001 certification. We are working towards ISO 22000, due in March."]
    web = FakeWeb(repo, run, docs=docs)
    turn = [{"action": "read_docs", "item": "R1", "query": "certifications", "reason": "r"}]
    wrong = {"answer": "confirmed", "sentences": [1], "credential": "held", "value": "ISO 27001"}
    final = researcher(repo, run, ScriptedAsk(turn, [wrong]), web).run([item])
    assert final["items"][0]["status"] == NOT_FOUND
    right = {
        "answer": "refuted",
        "sentences": [2],
        "credential": "planned",
        "value": "Working towards ISO 22000",
    }
    final = researcher(repo, run, ScriptedAsk(turn, [right]), web).run([item])
    assert (
        final["items"][0]["status"] == REFUTED
        and final["items"][0]["finding"]["credential"] == "planned"
    )


# ── eligible items ───────────────────────────────────────────────────────────


def _matrix(label="Direct", timing=None, reqs=None):
    return {
        "services": [{"id": "S1", "statement": "Forecasting", "source_id": "principal_doc:p", "quote": "We forecast."}],
        "needs": [
            {"id": "N1", "statement": "Cut waste", "kind": "stated_priority", "source_id": "client_doc:c",
             "quote": "Cut waste.", "match": {"label": label, "service_id": "S1" if label in ("Direct", "Partial") else None}},
        ],
        "timing": {"window_months": 6, "signals": timing or []},
        "facts": [],
        "requirements": reqs or [],
        "deal_breaker_settings": {"min_employees": {"value": 100}},
    }  # fmt: skip


def test_eligible_items_come_from_could_change_with_neutral_questions():
    m = _matrix(
        "Partial",
        reqs=[{"id": "R1", "statement": "Halal certified kitchens", "standard": "Halal", "level": "mandatory", "scope": "all", "status": "unknown"}],
    )  # fmt: skip
    o = decide(m, {"client_doc", "principal_doc"}, set(), confirmed=set())
    items = {i["id"]: i for i in eligible_items(o, m, ORG, TODAY)}
    assert {"N1", "R1"} <= set(items) and items["R1"]["channel"] == "seller_docs"
    assert "Halal" in items["R1"]["question"] and "Cut waste" in items["N1"]["question"]
    for i in items.values():
        assert "Pursue" not in i["question"] and "Monitor" not in i["question"]


def test_timing_and_size_are_web_items_built_from_the_name_only():
    m = _matrix("Direct")
    o = decide(m, {"client_doc", "principal_doc"}, set(), confirmed={"N1"})
    assert o["outcome"] == "Monitor"
    items = {i["id"]: i for i in eligible_items(o, m, ORG, TODAY)}
    assert items["timing"]["channel"] == "web" and "2026-06-26" in items["timing"]["question"]
    assert items["size"]["question"].startswith(
        f"How many employees (people, not stores) does {ORG}"
    )


def test_a_disputed_need_is_not_eligible():
    m = _matrix("Partial")
    o = decide(m, {"client_doc", "principal_doc"}, set(), disputed={"N1"}, confirmed=set())
    assert "N1" not in {i["id"] for i in eligible_items(o, m, ORG, TODAY)}


# ── merging ──────────────────────────────────────────────────────────────────


def test_a_confirmed_signal_is_merged_and_turns_monitor_into_pursue_once_confirmed():
    m = _matrix("Direct")
    item = {"id": "timing", "kind": "timing", "status": CONFIRMED, "finding": {
        "source_id": "research_page:x", "sentences": [1], "quote": "q", "quote_parts": ["q"],
        "value": "Opened a tender", "statement": "Opened a tender", "date": "2026-11-02",
        "date_source": "event date in the cited text", "url": URL}}  # fmt: skip
    merged, added = apply_findings(m, [item], TODAY, 6)
    assert added == [{"item": "timing", "what": "timing:0"}]
    s = merged["timing"]["signals"][0]
    assert s["found_by"] == "researcher" and s["within_window"] and s["date_read_by"] == "source"
    assert m["timing"]["signals"] == []  # the input is not changed
    kinds = {"client_doc", "principal_doc"}
    assert decide(merged, kinds, set(), confirmed={"N1", "timing:0"})["outcome"] == "Pursue"
    assert decide(merged, kinds, set(), confirmed={"N1"})["outcome"] == "Monitor"


def test_a_seller_finding_updates_the_requirement_or_need():
    m = _matrix("Unknown", reqs=[{"id": "R1", "statement": "s", "standard": "Halal", "level": "mandatory", "scope": "all", "status": "unknown"}])  # fmt: skip
    cite = {"source_id": "principal_doc:p", "sentences": [1], "quote": "q", "quote_parts": ["q"]}
    items = [
        {"id": "R1", "kind": "requirement", "status": CONFIRMED, "finding": cite | {"value": "We are Halal certified", "credential": "held"}},
        {"id": "N1", "kind": "need", "status": CONFIRMED, "finding": cite | {"value": "Waste analytics", "label": "Direct"}},
    ]  # fmt: skip
    merged, added = apply_findings(m, items, TODAY, 6)
    r = merged["requirements"][0]
    assert (r["status"], r["credential_id"], r["checked_by"], r["basis"]) == (
        "met",
        "K1",
        "researcher",
        "self-declared",
    )
    n = merged["needs"][0]["match"]
    assert (n["label"], n["service_id"], n["matched_by"]) == ("Direct", "S2", "researcher")
    assert merged["counts"]["direct"] == 1 and len(added) == 2


def test_refuted_and_not_found_web_findings_change_nothing():
    m = _matrix("Direct")
    items = [
        {"id": "distress", "kind": "distress", "status": REFUTED, "finding": {"source_id": "x", "sentences": [1], "quote": "q", "quote_parts": ["q"], "value": "sound"}},
        {"id": "timing", "kind": "timing", "status": NOT_FOUND, "finding": None},
    ]  # fmt: skip
    merged, added = apply_findings(m, items, TODAY, 6)
    assert added == [] and merged == m


# ── the pipeline step ────────────────────────────────────────────────────────


class FakeBudget:
    def __init__(self, left=100):
        self.left = left
        self.config = type("C", (), {"safety_margin": 2})()

    def remaining(self):
        return self.left


def _step(repo, run, **kw):
    m = _matrix("Direct")
    o = decide(m, {"client_doc", "principal_doc"}, set(), confirmed={"N1"})
    args = dict(
        enabled=True, repo=repo, run_id=run, org=ORG, matrix=m, outcome=o,
        ask=ScriptedAsk(full_timing_turns(), [CONFIRM_TIMING], plan={"plan": [{"item": "timing"}]}),
        budget=FakeBudget(), tools=FakeWeb(repo, run).tools(), today=TODAY,
    )  # fmt: skip
    return research_step(**(args | kw))


def test_research_step_records_its_work_and_returns_the_merged_matrix(repo, run):
    artifact, merged = _step(repo, run)
    assert artifact["status"] == "completed" and artifact["outcome_before"]["outcome"] == "Monitor"
    timing = next(i for i in artifact["items"] if i["id"] == "timing")
    assert timing["status"] == CONFIRMED and timing["finding"]["url"] == URL
    assert artifact["usage"]["llm_calls"] <= artifact["caps"]["llm_calls"]
    assert merged["timing"]["signals"][0]["found_by"] == "researcher"


@pytest.mark.parametrize(
    "kw,reason",
    [
        ({"enabled": False}, "Turned off"),
        ({"budget": FakeBudget(left=10)}, "Today's Gemini budget"),
    ],
)
def test_research_step_skips_with_a_reason(repo, run, kw, reason):
    artifact, merged = _step(repo, run, **kw)
    assert artifact["status"] == "skipped" and artifact["reason"].startswith(reason)
    assert merged is None


def test_research_step_skips_below_300_serper_credits(repo, run):
    repo.record_usage(None, "serper", "x", "search", 2201, cached=False)
    artifact, _ = _step(repo, run)
    assert artifact["status"] == "skipped" and "299 Serper credits" in artifact["reason"]


def test_research_step_skips_when_no_item_is_eligible(repo, run):
    # A proven deal-breaker from the client's own document: rule 1, nothing to research.
    m = _matrix("Direct")
    o = {"outcome": "Do Not Pursue", "rule": 1, "could_change": [], "disputed": [],
         "requirements": [], "deal_breakers": {"size": {"status": "proven", "source_id": "client_doc:c"}}}  # fmt: skip
    artifact, _ = _step(repo, run, matrix=m, outcome=o)
    assert artifact["status"] == "skipped" and artifact["reason"].startswith("No open item")


def test_a_failing_loop_is_recorded_and_changes_nothing(repo, run):
    def broken(*a):
        raise RuntimeError("model down")

    artifact, merged = _step(repo, run, ask=broken)
    assert artifact["status"] == "failed" and "outcome stands" in artifact["reason"]
    assert merged is None


def test_counted_items_are_eligible_only_from_public_sources():
    from edge.research import refutations

    signal = {"statement": "Opened a tender", "date": "2026-11-02", "within_window": True,
              "source_id": "news:n", "quote": "q"}  # fmt: skip
    m = _matrix("Direct", timing=[signal])
    o = decide(m, {"client_doc", "principal_doc", "news"}, set(), confirmed={"N1", "timing:0"})
    assert o["outcome"] == "Pursue"
    items = {i["id"]: i for i in eligible_items(o, m, ORG, TODAY)}
    assert items["timing:0"]["counted"] and "cancelled" in items["timing:0"]["question"]
    private = _matrix("Direct", timing=[signal | {"source_id": "client_doc:c"}])
    o = decide(private, {"client_doc", "principal_doc"}, set(), confirmed={"N1", "timing:0"})
    assert "timing:0" not in {i["id"] for i in eligible_items(o, private, ORG, TODAY)}
    # refuted and counted: a dispute; refuted but not counted, or not found: nothing
    f = {"source_id": "s", "sentences": [1], "quote": "q", "quote_parts": ["q"], "value": "v"}
    assert [
        d["item"]
        for d in refutations([{"id": "timing:0", "counted": True, "status": REFUTED, "finding": f}])
    ] == ["timing:0"]
    assert refutations([{"id": "timing", "counted": False, "status": REFUTED, "finding": f}]) == []
    assert (
        refutations([{"id": "timing:0", "counted": True, "status": NOT_FOUND, "finding": None}])
        == []
    )


@pytest.mark.parametrize(
    "org,url,ok",
    [
        ("Burger King", "https://banking-news.com/a", False),
        ("Burger King", "https://www.burgerking.com/news", True),
        ("Burger King", "https://burger-king.co.uk/x", True),
        ("Burger King", "https://kingburgerreviews.com/x", False),
        ("Burger King Corp", "https://bk.burgerking.com/x", True),
        ("Korvessa Foods", "https://korvessa.com/n", False),
    ],
)
def test_the_domain_must_carry_the_whole_name(org, url, ok):
    assert company_check(org, url, f"{org} opened a site.", "", [])[0] is ok


def test_names_and_anchors_match_whole_words():
    # "Burger Kingdom" is not "Burger King"; "Leeds" is not inside "Leedsbridge"
    assert not company_check("Burger King", URL2, "Burger Kingdom opened.", "", [])[0]
    assert not company_check(ORG, URL2, f"{ORG} of Leedsbridge.", "Leeds", ["Based in Leeds."])[0]
    assert company_check(ORG, URL2, f"{ORG} of Leeds.", "Leeds", ["Based in Leeds."])[0]


COUNTED = {
    "id": "timing:0",
    "kind": "timing",
    "channel": "web",
    "question": f"Is this still going ahead for {ORG}, or was it cancelled, postponed or denied: "
    "Opened a tender for kitchen software (2026-11-02)?",
    "about": "Opened a tender for kitchen software (2026-11-02)",
    "counted": True,
}


def _refute(repo, run, page, same_event=True):
    turns = [
        search("timing:0", "support", f'"{ORG}" tender'),
        search("timing:0", "oppose", f'"{ORG}" tender cancelled'),
        read("timing:0"),
    ]
    check = {"answer": "refuted", "sentences": [1], "value": "v", "same_event": same_event,
             "identity_sentence": 1, "identity_anchor": "Lisbon"}  # fmt: skip
    ask = ScriptedAsk(turns, [check])
    final = researcher(repo, run, ask, FakeWeb(repo, run, pages={URL: {"text": page}})).run(
        [COUNTED]
    )
    return final, ask


def test_the_check_for_a_counted_signal_names_that_event(repo, run):
    page = "Korvessa Foods, the Lisbon group, cancelled its kitchen software tender. More."
    final, ask = _refute(repo, run, page)
    [check_prompt] = [u for n, u in ask.calls if n == CHECK_NODE]
    assert "Opened a tender for kitchen software (2026-11-02)" in check_prompt
    assert "this same event" in check_prompt
    assert final["items"][0]["status"] == REFUTED


def test_news_about_a_different_event_does_not_refute_a_counted_signal(repo, run):
    page = "Korvessa Foods, the Lisbon group, closed its Porto bakery last week. More."
    final, _ = _refute(repo, run, page)
    assert final["items"][0]["status"] == NOT_FOUND
    assert "different event" in final["steps"][2]["check"]["reason"]


def test_a_refutation_the_checker_does_not_tie_to_the_event_does_not_count(repo, run):
    page = "Korvessa Foods, the Lisbon group, cancelled its kitchen software tender. More."
    final, _ = _refute(repo, run, page, same_event=False)
    assert final["items"][0]["status"] == NOT_FOUND
