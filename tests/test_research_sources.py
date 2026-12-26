"""How the Researcher chooses sources (owner, 2026-12-26, after live run 565270c5): short
source-type queries with today's date, each result shown with its domain, a second look
before reading a weak page, and the run's own collected public results readable too.
Scripted model and fake tools: no network."""

import pytest

from edge.research import CHECK_NODE, CONFIRMED, NOT_FOUND, Tools
from edge.search import COLLECTED_KINDS, collected_links, save_links
from edge.sources import register_sources
from tests.test_research import (
    CLIENT_DOC,
    CONFIRM_TIMING,
    ORG,
    PUBLIC,
    TIMING_ITEM,
    TODAY,
    URL,
    FakeWeb,
    ScriptedAsk,
    read,
    researcher,
    search,
)

OWN = "https://www.korvessafoods.com/press/plans"
NEWS = "https://news.example.com/korvessa-plans"


@pytest.fixture
def run(repo):
    run_id = repo.create_run(ORG)
    repo.add_source(run_id, "client_doc:c", "client_doc", CLIENT_DOC)
    repo.add_source(run_id, "web_company_overview:o", "web_company_overview", PUBLIC)
    return run_id


class Recording:
    """Keeps every system prompt and user prompt the Researcher sends."""

    def __init__(self, inner):
        self.inner, self.prompts = inner, []

    def __call__(self, node, system, user):
        self.prompts.append((node, system, user))
        return self.inner(node, system, user)


class CollectedWeb(FakeWeb):
    def __init__(self, repo, run_id, collected=(), **kw):
        super().__init__(repo, run_id, **kw)
        self.collected = list(collected)

    def tools(self) -> Tools:
        t = super().tools()
        return Tools(t.search, t.read_page, t.read_docs, t.store_page, lambda: self.collected)


# ── 1. queries ───────────────────────────────────────────────────────────────


def test_the_agent_is_told_todays_date_and_to_aim_short_queries_at_a_source_type(repo, run):
    ask = Recording(ScriptedAsk([search("timing", "support", f"{ORG} annual report 2026")]))
    researcher(repo, run, ask, FakeWeb(repo, run)).run([TIMING_ITEM])
    turns = [(s, u) for n, s, u in ask.prompts if n != CHECK_NODE]
    assert all(f"Today's date: {TODAY.isoformat()}" in u for _, u in turns)
    system = turns[0][0]
    for phrase in ("short, natural", "annual report", "investor relations", "press release",
                   "CEO interview", "the current or previous year"):  # fmt: skip
        assert phrase in system, phrase


# ── 2. a second look before reading ─────────────────────────────────────────


def test_results_show_domain_title_date_and_snippet_and_mark_the_company_site(repo, run):
    results = [
        {"link": OWN, "title": "Our plans for 2027", "date": "Dec 1, 2026", "snippet": "We plan to"},
        {"link": NEWS, "title": "Korvessa expands", "date": "Nov 2, 2026", "snippet": "The group"},
    ]  # fmt: skip
    ask = Recording(ScriptedAsk([search("timing", "support", f"{ORG} press release 2026")]))
    final = researcher(repo, run, ask, FakeWeb(repo, run, results=results)).run([TIMING_ITEM])
    after = [u for n, _, u in ask.prompts if n != CHECK_NODE][2]  # the turn after the search
    assert (
        "korvessafoods.com (the company's own site) | Our plans for 2027 | Dec 1, 2026 | We plan to"
        in after
    )
    assert "news.example.com | Korvessa expands | Nov 2, 2026 | The group" in after
    # the step keeps what the agent saw, snippets included
    assert final["steps"][0]["results"][0]["snippet"] == "We plan to"
    assert final["steps"][0]["results"][0]["domain"] == "korvessafoods.com"


def test_the_agent_is_told_to_search_again_before_reading_a_weak_page(repo, run):
    ask = Recording(ScriptedAsk())
    researcher(repo, run, ask, FakeWeb(repo, run)).run([TIMING_ITEM])
    system = ask.prompts[0][1]
    assert "the company's own site, a filing or regulator, or an established news outlet" in system
    assert "use a remaining search with a different angle" in system


# ── 3. the run's own collected public results ──────────────────────────────

COLLECTED = [{"url": URL, "title": "Tender news", "date": "Nov 2, 2026", "snippet": "Korvessa opened",
              "from": "news"}]  # fmt: skip
# The searches find another page (two empty steps in a row would end the loop).
OTHER_RESULT = [{"link": "https://blog.example.net/x", "title": "Blog", "date": "Nov 3, 2026"}]


def test_a_collected_public_result_is_listed_and_can_be_read_with_the_same_checks(repo, run):
    turns = [
        search("timing", "support", f"{ORG} tender 2026"),
        search("timing", "oppose", f"{ORG} tender cancelled"),
        read("timing", URL),
    ]
    web = CollectedWeb(repo, run, collected=COLLECTED, results=OTHER_RESULT)
    ask = Recording(ScriptedAsk(turns, [CONFIRM_TIMING]))
    final = researcher(repo, run, ask, web).run([TIMING_ITEM])
    first = [u for n, _, u in ask.prompts if n != CHECK_NODE][1]
    assert "Already collected in this run" in first and "news.example.com | Tender news" in first
    assert final["steps"][2]["status"] == "done" and web.read == [URL]
    item = final["items"][0]
    assert item["status"] == CONFIRMED and item["finding"]["url"] == URL
    assert item["finding"]["company_check"]  # the same company and date checks applied


def test_a_collected_page_about_another_company_still_fails_the_company_check(repo, run):
    other = "Korvessa Foods of Ohio, a feed mill, opened a tender on 2026-11-02. More text."
    turns = [
        search("timing", "support", f"{ORG} tender 2026"),
        search("timing", "oppose", f"{ORG} tender cancelled"),
        read("timing", URL),
    ]
    check = CONFIRM_TIMING | {"identity_anchor": "Ohio"}
    web = CollectedWeb(
        repo, run, collected=COLLECTED, results=OTHER_RESULT, pages={URL: {"text": other}}
    )
    final = researcher(repo, run, ScriptedAsk(turns, [check]), web).run([TIMING_ITEM])
    assert final["items"][0]["status"] == NOT_FOUND
    assert "company check failed" in final["steps"][2]["check"]["reason"]


def test_a_url_neither_searched_nor_collected_is_still_refused(repo, run):
    web = CollectedWeb(repo, run, collected=COLLECTED)
    final = researcher(repo, run, ScriptedAsk([read("timing", "https://evil.example/x")]), web).run(
        [TIMING_ITEM]
    )
    assert final["steps"][0]["rejected"] == "the URL was not returned by a search in this run"


def test_collected_links_come_only_from_the_runs_web_and_news_results(repo, run):
    fetched = "2026-12-26T00:00:00+00:00"
    save_links(run, "news", [{"link": NEWS, "title": "T", "snippet": "S", "date": "2 days ago"},
                             {"link": "not a url"}], fetched, repo)  # fmt: skip
    save_links(run, "web", [{"link": OWN, "title": "Own", "snippet": "P"}], fetched, repo)
    save_links(run, "news", [{"link": NEWS, "title": "T again"}], fetched, repo)  # no duplicate
    register_sources("client_doc", ["https://client.example/secret is in a client document."], run, repo)  # fmt: skip
    links = collected_links(repo, run)
    assert [(x["url"], x["from"]) for x in links] == [(NEWS, "news"), (OWN, "web")]
    assert links[0]["iso_date"] == "2026-12-24"
    assert set(COLLECTED_KINDS) == {"news", "web"}


def test_the_news_and_web_tools_save_the_links_they_return(repo, monkeypatch):
    import edge.repository
    import mcp_server

    monkeypatch.setattr(mcp_server, "get_repository", lambda: repo)
    monkeypatch.setattr(edge.repository, "get_repository", lambda url=None: repo)
    run_id = repo.create_run(ORG)
    monkeypatch.setenv("EDGE_RUN_ID", run_id)

    class Client:
        def search(self, q, kind="search", num=5, node="search"):
            row = {"link": f"https://{kind}.example/{node}", "title": node, "snippet": "s"}
            return {("news" if kind == "news" else "organic"): [row],
                    "_fetched_at": "2026-12-26T00:00:00+00:00"}  # fmt: skip

    monkeypatch.setattr(mcp_server, "_search_client", lambda: Client())
    mcp_server.fetch_target_client_latest_news(ORG)
    mcp_server.fetch_target_client_info(ORG)
    links = collected_links(repo, run_id)
    assert {x["from"] for x in links} == {"news", "web"}
    assert "https://news.example/news_execution_signals" in {x["url"] for x in links}
    assert len(links) == 2 + 7  # two news queries, seven web topics


# ── 4. what counts as a plan ─────────────────────────────────────────────────


def test_the_check_says_a_stated_plan_or_launched_strategy_is_a_need():
    from edge.research import _CHECK_RULES

    rule = _CHECK_RULES["priorities"]
    for phrase in ("plans, aims or has launched a strategy", "is a current plan",
                   "quote it as stated", "add no need it does not mention",
                   "A past opening or launch alone is not a plan"):  # fmt: skip
        assert phrase in rule, phrase
