"""General fixes after live runs a6654743 and f10b479e (owner, 2026-12-26). Nothing here is
about one company: the examples are invented. Fakes only; no network, no LLM."""

import json
from datetime import date

import pytest

import edge.needs as needs
from edge.crosscheck import NOT_CHECKED, PARTLY, build_claims, cross_check, user_prompt
from edge.needs import build_need_matrix, names_standard
from edge.outcome import PURSUE, QUALIFY, decide
from edge.research import NOT_FOUND, Caps, company_check, eligible_items
from tests.test_research import (
    ORG,
    TODAY,
    URL,
    URL2,
    ScriptedAsk,
    read,
    researcher,
    search,
)
from tests.test_research import _matrix as research_matrix

# ── 1. credentials matched by the standard named ────────────────────────────

CLIENT = (
    "We need help cutting waste in our kitchens. "
    "Suppliers must comply with FDA/USDA rules in the US. "
    "Halal certification is required across the Middle East. "
    "Every supplier must follow HACCP."
)
SELLER = (
    "We cut kitchen waste for restaurant groups. "
    "We comply with US FDA, Halal and ISO 22000 standards. "
    "We have held USDA approval since 2019."
)
SOURCES = {"client_doc:c": CLIENT, "principal_doc:p": SELLER}


def _req(rid, sentence, standard, scope="all"):
    return {"id": rid, "statement": f"requirement {rid}", "standard": standard,
            "level": "mandatory", "scope": scope, "source_id": "client_doc:c",
            "sentences": [sentence]}  # fmt: skip


def _cred(kid, statement, sentence=2, kind="held"):
    return {"id": kid, "statement": statement, "kind": kind, "source_id": "principal_doc:p",
            "sentences": [sentence]}  # fmt: skip


def _company(*creds):
    return {
        "services": [{"id": "S1", "statement": "Waste cutting", "source_id": "principal_doc:p",
                      "sentences": [1]}],
        "credentials": list(creds),
    }  # fmt: skip


def _client(*reqs):
    return {
        "needs": [{"id": "N1", "statement": "Cut waste", "kind": "stated_priority",
                   "source_id": "client_doc:c", "sentences": [1]}],
        "requirements": list(reqs),
    }  # fmt: skip


def _req_row(m, rid):
    return next(r for r in m["requirements"] if r["id"] == rid)


def _build(company, client, checks=None):
    match = [{"need_id": "N1", "service_id": "S1", "label": "Direct", "reason": "r"}]
    return build_need_matrix(
        company, client, match, SOURCES, today=TODAY, requirement_checks=checks or []
    )


def test_a_requirement_matches_a_credential_by_the_standard_named():
    # "Halal certification" is met by a seller credential named "Halal", with no Scorer check.
    m = _build(
        _company(_cred("K1", "Halal")), _client(_req("R1", 3, "Halal certification", "part"))
    )
    r = _req_row(m, "R1")
    assert (r["status"], r["credential_id"], r["checked_by"]) == ("met", "K1", "code")
    # The region is the client's; the seller's text does not confirm it.
    assert r["scope_confirmed"] is False and "not confirmed" in r["reason"]
    o = decide(m, {"client_doc", "principal_doc"}, set())
    assert o["requirements"][0]["gating"] == "none"
    assert any("R1" in g["text"] and "not confirmed" in g["text"] for g in o["gaps"])


def test_each_named_standard_is_checked_on_its_own():
    only_fda = _build(_company(_cred("K1", "US FDA")), _client(_req("R1", 2, "FDA/USDA", "part")))
    r = _req_row(only_fda, "R1")
    assert r["status"] == "unknown"
    assert [(p["standard"], p["status"]) for p in r["parts"]] == [
        ("FDA", "held"),
        ("USDA", "no seller statement"),
    ]
    both = _build(
        _company(_cred("K1", "US FDA"), _cred("K2", "USDA approval", 3)),
        _client(_req("R1", 2, "FDA/USDA", "part")),
    )
    assert _req_row(both, "R1")["status"] == "met"


def test_different_standards_are_never_equal():
    # The client wants HACCP; the seller holds ISO 22000. Even a Scorer "Met" stays unknown.
    checks = [{"requirement_id": "R1", "status": "Met", "credential_id": "K1", "reason": "r"}]
    m = _build(_company(_cred("K1", "ISO 22000")), _client(_req("R1", 4, "HACCP")), checks)
    assert _req_row(m, "R1")["status"] == "unknown"
    assert not names_standard("ISO 2200", "ISO 22000")
    assert not names_standard("FDA", "USDA approval")
    assert names_standard("ISO 27001", "ISO27001") and names_standard("SOC 2", "SOC-2")


# ── 2. Researcher eligibility: the items blocking the rule that fired ───────


def test_items_blocking_the_rule_are_eligible_even_when_no_single_one_changes_it():
    reqs = [
        {"id": r, "statement": f"Standard {r}", "standard": f"STD-{r}", "level": "mandatory",
         "scope": "part", "status": "unknown"}
        for r in ("R1", "R2")
    ]  # fmt: skip
    m = research_matrix("Direct", reqs=reqs)
    o = decide(m, {"client_doc", "principal_doc"}, set(), confirmed={"N1"})
    assert (o["outcome"], o["rule"]) == (QUALIFY, 4)
    assert not [c for c in o["could_change"] if c["kind"] == "requirement"]  # none decisive alone
    items = {i["id"]: i for i in eligible_items(o, m, ORG, TODAY)}
    assert {"R1", "R2"} <= set(items) and items["R1"]["channel"] == "seller_docs"
    assert Caps().items == 2  # the Researcher still works on at most two


# ── 3. cross-check: context, Partial wording, whose requirement ─────────────

HEADED = (
    "Supplier requirements\n"
    "We value long partnerships. Our partners serve many sites. "
    "The company operates under EU food safety standards and Halal rules. "
    "More text follows here."
)


def _headed_matrix(source_id="client_doc:h"):
    return {
        "needs": [],
        "services": [],
        "requirements": [
            {"id": "R1", "statement": "EU food safety standards", "standard": "EU food safety",
             "level": "mandatory", "scope": "part", "status": "unknown", "source_id": source_id,
             "quote": "The company operates under EU food safety standards and Halal rules.",
             "quote_parts": ["The company operates under EU food safety standards and Halal rules."]}
        ],
    }  # fmt: skip


def test_a_quote_under_a_heading_is_sent_with_its_heading():
    claims = build_claims(_headed_matrix(), {}, None, {"client_doc:h": HEADED})
    ctx = claims[0].evidence[0].context
    assert "Supplier requirements" in ctx and "EU food safety" in ctx


def test_a_partial_match_asks_only_whether_the_service_covers_part_of_the_need():
    m = {
        "services": [{"id": "S1", "statement": "Vendor consolidation", "source_id": "principal_doc:p",
                      "quote": "We consolidate vendors."}],
        "needs": [{"id": "N1", "statement": "Reduce supply chain fragmentation", "kind": "stated_priority",
                   "source_id": "client_doc:c", "quote": "Reduce fragmentation.",
                   "match": {"label": "Partial", "service_id": "S1"}}],
    }  # fmt: skip
    claim = {c.id: c for c in build_claims(m, {}, None, {})}["N1:match"].claim
    assert "covers at least part of" in claim and "not all" not in claim


class Judge:
    """A second model that rejects every claim whose text holds one of `reject`."""

    def __init__(self, reject=(), clock=None, step=0.0):
        self.reject, self.prompts, self.clock, self.step = list(reject), [], clock, step

    def __call__(self, system, user, tokens, schema=None):
        self.prompts.append(user)
        if self.clock is not None:
            self.clock[0] += self.step
        rows = [ln[6:].split(": ", 1) for ln in user.splitlines() if ln.startswith("CLAIM ")]
        return json.dumps({"verdicts": [
            {"id": r, "supported": not any(w in t for w in self.reject), "reason": "r"}
            for r, t in rows
        ]})  # fmt: skip


WEB_REQ_TEXT = "Regulatory compliance: food facilities follow HACCP. Records are kept."


def _web_req_matrix():
    m = _headed_matrix("web_enterprise_procurement_context:w")
    r = m["requirements"][0]
    r.update(statement="Compliance with HACCP", standard="HACCP",
             quote="Regulatory compliance: food facilities follow HACCP.",
             quote_parts=["Regulatory compliance: food facilities follow HACCP."])  # fmt: skip
    return m


def test_a_public_page_requirement_names_the_company_and_is_dropped_when_rejected():
    m = _web_req_matrix()
    sources = {"web_enterprise_procurement_context:w": WEB_REQ_TEXT}
    claims = build_claims(m, {}, None, sources, org="Bramble Foods")
    assert "Bramble Foods" in claims[0].claim and "not another company" in claims[0].claim
    res = cross_check(
        m, {}, None, sources, model="m", ask=Judge(["requires"]), prompt_tokens=4000,
        org="Bramble Foods",
    )  # fmt: skip
    assert [d["item"] for d in res.dropped_items] == ["R1"]
    assert "R1" not in res.disputed and "R1" not in res.rejected_items
    kept = needs.drop_items(m, res.dropped_items)
    assert kept["requirements"] == []
    assert any(
        d["id"] == "R1" and d["reason"].startswith("not_about_company") for d in kept["dropped"]
    )


def test_a_requirement_from_the_clients_own_document_stays_blocking_when_rejected():
    m = _headed_matrix()
    m["needs"] = research_matrix("Direct")["needs"]
    m["services"] = research_matrix("Direct")["services"]
    res = cross_check(
        m, {}, None, {"client_doc:h": HEADED}, model="m", ask=Judge(["requires"]),
        prompt_tokens=4000, org="Bramble Foods",
    )  # fmt: skip
    assert res.dropped_items == [] and "R1" in res.disputed
    o = decide(m, {"client_doc", "principal_doc"}, set(), set(res.disputed), set(res.confirmed))
    assert (o["outcome"], o["rule"]) == (QUALIFY, 4)
    assert o["requirements"][0]["status"] == "disputed"


# ── 4. cross-check speed and its time limit ─────────────────────────────────


def test_shared_evidence_is_sent_once_per_batch():
    m = {
        "services": [{"id": "S1", "statement": "Forecasting", "source_id": "principal_doc:p",
                      "quote": "We forecast demand."}],
        "needs": [{"id": "N1", "statement": "Cut waste", "kind": "stated_priority",
                   "source_id": "client_doc:c", "quote": "Our priority is cutting waste.",
                   "match": {"label": "Direct", "service_id": "S1"}}],
    }  # fmt: skip
    sources = {"client_doc:c": "Our priority is cutting waste. Other text.",
               "principal_doc:p": "We forecast demand. We are small."}  # fmt: skip
    prompt = user_prompt(build_claims(m, {}, None, sources))
    assert prompt.count("Our priority is cutting waste. Other text.") == 1


def _settings(**kw):
    from config import GroqSettings

    base = dict(api_key="k", model="m", rpm=30, rpd=100, tpm=8000, tpd=200000,
                max_request_tokens=5000, max_output_tokens=2500, reasoning_effort="low",
                timeout_seconds=60)  # fmt: skip
    return GroqSettings(**(base | kw))


class Http:
    def __init__(self, used=1000):
        self.used, self.calls = used, 0

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls += 1
        body = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                "usage": {"total_tokens": self.used}}  # fmt: skip

        class R:
            status_code = 200

            def json(self_inner):
                return body

        return R()


def _no_sleep(sleeps):
    """Records a wait and stops it: the clock in these tests never moves."""

    def sleep(seconds):
        sleeps.append(seconds)
        raise AssertionError(f"waited {seconds:.0f} s")

    return sleep


def test_groq_counts_the_tokens_a_request_really_used_not_its_reservation(repo):
    from edge.groq import GroqAsk

    run_id = repo.create_run("Bramble Foods")
    sleeps = []
    ask = GroqAsk(_settings(), repo, run_id, http=Http(used=1000), sleep=_no_sleep(sleeps),
                  monotonic=lambda: 0.0)  # fmt: skip
    ask("s", "u", 2500)
    ask("s", "u", 2500)  # 1,000 used + 5,000 reserved fits 8,000: no wait
    assert sleeps == []


def test_groq_never_waits_past_the_cross_check_deadline(repo):
    from edge.groq import GroqAsk, GroqUnavailable

    run_id = repo.create_run("Bramble Foods")
    sleeps = []
    ask = GroqAsk(_settings(), repo, run_id, http=Http(used=5000), sleep=_no_sleep(sleeps),
                  monotonic=lambda: 100.0, deadline=110.0)  # fmt: skip
    ask("s", "u", 2500)
    with pytest.raises(GroqUnavailable, match="time limit"):
        ask("s", "u", 2500)  # would have to wait about a minute; only 10 s are left
    assert sleeps == []


def _many_needs(n):
    services = [{"id": "S1", "statement": "Forecasting", "source_id": "principal_doc:p",
                 "quote": "We forecast demand."}]  # fmt: skip
    needs = [
        {"id": f"N{i}", "statement": f"Need number {i}", "kind": "stated_priority",
         "source_id": "client_doc:c", "quote": f"Need {i} is stated here.",
         "match": {"label": "Direct", "service_id": "S1"}}
        for i in range(1, n + 1)
    ]  # fmt: skip
    return {"services": services, "needs": needs}


def test_the_cross_check_stops_at_its_time_limit_and_leaves_the_rest_not_judged():
    clock = [0.0]
    judge = Judge(clock=clock, step=70.0)
    res = cross_check(
        _many_needs(12), {}, None, {}, model="m", ask=judge, prompt_tokens=300,
        seconds_left=lambda: 120.0 - clock[0],
    )  # fmt: skip
    assert len(judge.prompts) == 2  # 70 s each: a third batch would start past 120 s
    assert res.check_status == PARTLY and res.unchecked
    assert "time limit" in res.reason


def test_claims_left_unjudged_by_the_time_limit_never_reach_pursue():
    m = research_matrix("Direct", timing=[{"statement": "Opened a tender", "date": "2026-11-02",
                                           "within_window": True, "source_id": "news:n",
                                           "quote": "Opened a tender."}])  # fmt: skip
    res = cross_check(
        m, {}, None, {}, model="m", ask=Judge(), prompt_tokens=4000, seconds_left=lambda: 0.0
    )
    assert res.check_status == NOT_CHECKED and res.confirmed == []
    o = decide(m, {"client_doc", "principal_doc"}, set(), set(res.disputed), set(res.confirmed))
    assert o["outcome"] != PURSUE


def test_the_cross_check_is_its_own_stage():
    from edge.run_summary import STAGES

    assert "cross-check" in [name for name, _ in STAGES]


# ── 5. outreach content ─────────────────────────────────────────────────────


def _email(n, body="We saw your plan to open new kitchens and wanted to ask how you are "
                   "planning the supply side of that work this year."):  # fmt: skip
    kinds = {1: "intro", 2: "follow_up", 3: "soft_close"}
    return {"subject": f"Kitchen plans {n}", "body": body, "email_type": kinds[n],
            "email_number": n}  # fmt: skip


def outreach(**kw):
    dm = {"role_title": "Head of Supply Chain", "role_rationale": "Owns supplier choice.",
          "emails": [_email(1), _email(2), _email(3)]}  # fmt: skip
    base = {
        "org_name": "Bramble Foods", "principal_company_name": "P", "generated_at": "t",
        "outreach_strategy": "Start with supply chain; the kitchen rollout is the angle.",
        "decision_makers": [dm, {**dm, "role_title": "Chief Operating Officer"}],
        "first_call_questions": [{"about": "Q1", "question": "Which sites open first?"}],
    }  # fmt: skip
    return base | kw


ITEMS = [{"id": "Q1", "text": "N1 is Partial: cut waste"}]


def test_a_complete_outreach_has_no_problems():
    from edge.outreach import outreach_problems

    assert outreach_problems(outreach(), ITEMS) == []


@pytest.mark.parametrize(
    "change,why",
    [
        ({"outreach_strategy": "Test", "decision_makers": []}, "placeholder"),
        ({"decision_makers": []}, "no decision-maker"),
        ({"first_call_questions": []}, "first-call question"),
    ],
)
def test_placeholder_or_empty_outreach_is_rejected(change, why):
    from edge.outreach import outreach_problems

    assert any(why in p for p in outreach_problems(outreach(**change), ITEMS))


def test_outreach_never_names_an_invented_person():
    from edge.outreach import outreach_problems

    named = outreach()
    named["decision_makers"][0]["emails"][0]["body"] = "Dear John, " + _email(1)["body"]
    assert any("named person" in p for p in outreach_problems(named, ITEMS))
    ok = outreach()
    ok["decision_makers"][0]["emails"][0]["body"] = "Hi [first name], " + _email(1)["body"]
    assert outreach_problems(ok, ITEMS) == []


# ── 6. timing signals ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "Brand to launch limited-edition chocolate burger on Thursday at its flagship store",
        "Holiday meal pack drives nearly 50% traffic spike, per visit data",
        "Holiday Meals Boost Traffic at three chains",
        "New spicy menu item arrives for a limited time",
    ],
)
def test_promotions_menu_items_and_traffic_news_are_not_timing(text):
    assert needs.not_timing(text)


@pytest.mark.parametrize(
    "text",
    [
        "The company plans to offer delivery through a retail partner at 80% of restaurants",
        "Opened a tender for kitchen software on 2026-11-02",
        "Appoints a new chief executive officer",
        "Replaces its ordering system across all sites",
        "Announces a $200m investment in a new distribution centre",
        "Switches its main beef supplier",
    ],
)
def test_projects_tenders_expansion_investment_leadership_system_and_supplier_changes_count(text):
    assert needs.not_timing(text) is None


def test_a_promotion_cited_as_timing_is_dropped_with_its_text():
    client = _client()
    client["timing_signals"] = [{"statement": "Limited-edition burger launch", "date": None,
                                 "source_id": "news:x", "sentences": [1]}]  # fmt: skip
    sources = SOURCES | {"news:x": "Chain launches limited-edition burger for the holidays."}
    m = build_need_matrix(_company(), client, [], sources, today=TODAY)
    assert m["timing"]["signals"] == []
    assert any(d["item"] == "timing" and d["reason"].startswith("not_timing") for d in m["dropped"])


# ── 7. Researcher company check ─────────────────────────────────────────────

LEGAL_PUBLIC = "Bramble Foods Corporation is a restaurant group based in Leeds."


def test_a_sentence_saying_the_company_counts_when_the_page_names_its_legal_name():
    page = ("Bramble Foods Corp. (BRF) reported results on Monday. The Company plans to open "
            "40 restaurants in 2027.")  # fmt: skip
    ok, how = company_check(
        "Bramble", URL2, "The Company plans to open 40 restaurants in 2027.", "",
        [LEGAL_PUBLIC], page_title="Bramble earnings call", page_text=page,
    )  # fmt: skip
    assert ok, how


def test_a_legal_name_anchor_is_a_name_not_a_location():
    ok, how = company_check(
        "Bramble", URL2, "Bramble Foods Corp. plans to open 40 restaurants.",
        "Bramble Foods Corp.", [LEGAL_PUBLIC],
    )  # fmt: skip
    assert ok, how


def test_a_same_name_company_is_still_rejected():
    page = "Bramble Logistics Ltd. moves freight. The Company plans to open 40 depots."
    ok, how = company_check(
        "Bramble", URL2, "The Company plans to open 40 depots.", "", [LEGAL_PUBLIC],
        page_title="Bramble Logistics news", page_text=page,
    )  # fmt: skip
    assert not ok and "legal name" in how


def test_the_company_on_a_page_that_never_names_it_is_rejected():
    ok, _ = company_check(
        "Bramble", URL2, "The Company plans to open 40 restaurants.", "", [LEGAL_PUBLIC],
        page_title="Restaurant news", page_text="The Company plans to open 40 restaurants.",
    )  # fmt: skip
    assert not ok


# ── 8. Researcher order: a search before the last page read ────────────────

COLLECTED_TWO = [
    {"url": URL, "title": "Tender news", "date": "Nov 2, 2026", "snippet": "s", "from": "news"},
    {"url": URL2, "title": "Other news", "date": "Nov 3, 2026", "snippet": "s", "from": "news"},
]


@pytest.fixture
def run(repo):
    from tests.test_research import CLIENT_DOC, PUBLIC

    run_id = repo.create_run(ORG)
    repo.add_source(run_id, "client_doc:c", "client_doc", CLIENT_DOC)
    repo.add_source(run_id, "web_company_overview:o", "web_company_overview", PUBLIC)
    return run_id


def test_the_last_page_read_needs_a_search_first(repo, run):
    from tests.test_research import PAGE, TIMING_ITEM
    from tests.test_research_sources import CollectedWeb

    web = CollectedWeb(repo, run, collected=COLLECTED_TWO, pages={URL: {"text": PAGE},
                                                                  URL2: {"text": PAGE}})  # fmt: skip
    turns = [
        read("timing", URL),
        read("timing", URL2),
        search("timing", "support", f"{ORG} tender 2026"),
    ]
    final = researcher(repo, run, ScriptedAsk(turns), web).run([TIMING_ITEM])
    second = final["steps"][1]
    assert second["status"] == "rejected" and "search" in second["rejected"]
    assert final["steps"][2]["action"] == "search"


def test_a_page_read_is_allowed_once_the_item_has_a_search(repo, run):
    from tests.test_research import TIMING_ITEM

    turns = [read("timing", URL), search("timing", "support", f"{ORG} tender 2026"),
             read("timing", "https://blog.example.net/x")]  # fmt: skip
    from tests.test_research_sources import CollectedWeb

    results = [{"link": "https://blog.example.net/x", "title": "Blog", "date": "Nov 3, 2026"}]
    web = CollectedWeb(repo, run, collected=COLLECTED_TWO[:1], results=results,
                       pages={URL: {"text": "x"}, "https://blog.example.net/x": {"text": "y"}})  # fmt: skip
    final = researcher(repo, run, ScriptedAsk(turns), web).run([TIMING_ITEM])
    assert [s["status"] for s in final["steps"][:3]] == ["done", "done", "done"]
    assert final["items"][0]["status"] == NOT_FOUND


# ── 9. CrewAI verbose output off unless asked for ───────────────────────────


def test_crew_verbose_is_off_by_default(monkeypatch):
    import config

    monkeypatch.delenv("EDGE_CREW_VERBOSE", raising=False)
    assert config.crew_verbose() is False
    monkeypatch.setenv("EDGE_CREW_VERBOSE", "on")
    assert config.crew_verbose() is True


def test_main_never_hard_codes_verbose_crews_or_agents():
    from pathlib import Path

    assert "verbose=True" not in Path(__file__).parents[1].joinpath("main.py").read_text("utf-8")


# ── D. a dropped need keeps its text ────────────────────────────────────────


def test_a_dropped_need_keeps_its_statement_and_quote():
    client = {"needs": [{"id": "N1", "statement": "Cut waste", "kind": "stated_priority",
                         "source_id": "client_doc:d", "sentences": [1]}]}  # fmt: skip
    sources = {"client_doc:d": "We reduced kitchen waste by 20% last year."}
    m = build_need_matrix(_company(), client, [], sources, today=date(2026, 12, 26))
    [d] = [d for d in m["dropped"] if d["item"] == "need"]
    assert d["statement"] == "Cut waste"
    assert d["quote"] == "We reduced kitchen waste by 20% last year."


# ── before merge (owner, 2026-12-26) ────────────────────────────────────────


def test_finish_is_refused_while_a_finding_still_needs_its_second_search(repo, run):
    # Run b51b92e6: a confirmed priority was lost because the agent finished before its
    # "outdated" search, with searches and turns left.
    from tests.test_research import CONFIRM_TIMING, TIMING_ITEM, FakeWeb

    turns = [
        search("timing", "support", f'"{ORG}" tender 2026'),
        read("timing"),
        {"action": "finish", "reason": "done"},
        search("timing", "oppose", f'"{ORG}" tender cancelled'),
    ]
    final = researcher(repo, run, ScriptedAsk(turns, [CONFIRM_TIMING]), FakeWeb(repo, run)).run(
        [TIMING_ITEM]
    )
    refused = final["steps"][2]
    assert refused["action"] == "finish" and refused["status"] == "rejected"
    assert "'oppose' search" in refused["rejected"] and "timing" in refused["rejected"]
    assert final["steps"][3]["direction"] == "oppose"
    assert final["items"][0]["status"] == "confirmed"


def test_finish_is_allowed_when_no_search_is_left(repo, run):
    from tests.test_research import CONFIRM_TIMING, TIMING_ITEM, FakeWeb

    turns = [search("timing", "support", f'"{ORG}" tender 2026'), read("timing"),
             {"action": "finish", "reason": "done"}]  # fmt: skip
    final = researcher(
        repo, run, ScriptedAsk(turns, [CONFIRM_TIMING]), FakeWeb(repo, run),
        caps=Caps(searches=1),
    ).run([TIMING_ITEM])  # fmt: skip
    assert final["steps"][2]["status"] == "done"


def _req_state(rid, statement, status="unknown", gating="open"):
    return {"id": rid, "statement": statement, "standard": statement, "level": "mandatory",
            "scope": "part", "status": status, "plan": False, "gating": gating}  # fmt: skip


RULE4 = {
    "rule": 4,
    "requirements": [
        _req_state("R1", "FDA/USDA"),
        _req_state("R2", "EU food safety standards", "disputed"),
        _req_state("R3", "Halal certification", "disputed"),
    ],
    "could_change": [{"kind": "need", "item": "N5", "text": "If N5 (Partial) is found Direct: Pursue (rule 6)."}],
    "gaps": [
        {"kind": "size", "text": "No quoted headcount; the minimum client size is not checked against a figure."},
        {"kind": "requirement", "id": "R1", "text": "R1 (unknown): FDA/USDA"},
        {"kind": "disputed", "id": "R2", "text": "R2 is disputed (by the review, the cross-check or the Researcher). R2: EU food safety standards"},
        {"kind": "disputed", "id": "R3", "text": "R3 is disputed (by the review, the cross-check or the Researcher). R3: Halal certification"},
    ],
}  # fmt: skip
SAME_SENTENCE = "The company operates under EU food safety standards and Halal certification."
RULE4_MATRIX = {"requirements": [
    {"id": "R1", "source_id": "client_doc:c", "quote": "Suppliers must meet FDA/USDA rules."},
    {"id": "R2", "source_id": "client_doc:c", "quote": SAME_SENTENCE},
    {"id": "R3", "source_id": "client_doc:c", "quote": SAME_SENTENCE},
]}  # fmt: skip


def test_first_call_items_put_what_blocks_the_rule_first():
    from edge.outreach import open_items

    items = open_items(RULE4, RULE4_MATRIX, client_rejected={"R2", "R3"})
    texts = [i["text"] for i in items]
    # the blockers of rule 4 (the requirements), then could_change, then other gaps
    assert texts[0].startswith("R1") and "R2, R3" in texts[1]
    assert texts[2].startswith("If N5") and texts[3].startswith("No quoted headcount")
    assert [i["id"] for i in items] == ["Q1", "Q2", "Q3", "Q4"]


def test_a_requirement_groq_rejected_asks_whether_the_client_requires_it():
    from edge.outreach import open_items

    items = open_items(RULE4, RULE4_MATRIX, client_rejected={"R2", "R3"})
    combined = [i for i in items if "R2" in i["text"]]
    assert len(combined) == 1  # one question for both, quoted from the same sentence
    text = combined[0]["text"]
    assert "whether the client requires" in text and "of its suppliers" in text
    assert "EU food safety standards" in text and "Halal certification" in text
