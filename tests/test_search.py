"""Serper adapter and the web/news tools with fake HTTP (no network)."""

import pytest

from edge.search import SERPER_ENDPOINTS, SearchConfigError, SerperClient


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload

    def raise_for_status(self):
        pass


class FakeHttp:
    def __init__(self):
        self.calls = []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        if url == SERPER_ENDPOINTS["news"]:
            return FakeResponse(
                {
                    "news": [
                        {
                            "title": "Acme opens plant",
                            "snippet": "New site.",
                            "date": "1 day ago",
                            "source": "Example News",
                        }
                    ]
                }
            )
        return FakeResponse({"organic": [{"snippet": "Acme makes widgets."}]})


def test_cache_hit_avoids_second_call_and_logs_credits(repo):
    run_id = repo.create_run("Acme")
    http = FakeHttp()
    c = SerperClient(api_key="k", http=http, repo=repo, run_id=run_id)
    a = c.search("acme", kind="news", node="news_x")
    b = c.search("acme", kind="news", node="news_x")
    assert a == b and len(http.calls) == 1
    assert http.calls[0][0] == SERPER_ENDPOINTS["news"]
    assert http.calls[0][1]["headers"]["X-API-KEY"] == "k"
    u = repo.usage_summary(run_id)["serper"]
    assert u == {"units": 1, "calls": 1, "cache_hits": 1, "by_node": {"news_x": 1}}


def test_cache_shared_across_runs(repo):
    http = FakeHttp()
    SerperClient(api_key="k", http=http, repo=repo, run_id=repo.create_run("A")).search("q")
    r2 = repo.create_run("B")
    SerperClient(api_key="k", http=http, repo=repo, run_id=r2).search("q")
    assert len(http.calls) == 1
    assert repo.usage_summary(r2)["serper"]["units"] == 0


def test_missing_key_raises_only_on_uncached_call(repo):
    c = SerperClient(api_key="", http=FakeHttp(), repo=repo, run_id=None)
    with pytest.raises(SearchConfigError):
        c.search("q")


def test_unknown_kind(repo):
    with pytest.raises(ValueError):
        SerperClient(api_key="k", http=FakeHttp(), repo=repo).search("q", kind="images")


@pytest.fixture
def tools(monkeypatch, repo):
    import edge.repository
    import mcp_server

    run_id = repo.create_run("Acme")
    monkeypatch.setenv("EDGE_RUN_ID", run_id)
    monkeypatch.setattr(edge.repository, "get_repository", lambda url=None: repo)
    http = FakeHttp()
    monkeypatch.setattr(
        mcp_server, "_search_client", lambda: SerperClient(api_key="k", http=http, repo=repo)
    )
    return mcp_server, run_id, http


def test_news_tool_returns_sources_and_records_credits(tools, repo):
    mcp, run_id, http = tools
    out = mcp.fetch_target_client_latest_news("Acme")
    assert out["execution_signals"][0]["source_id"].startswith("news:")
    assert "Acme opens plant" in out["execution_signals"][0]["content"]
    assert repo.usage_summary(run_id)["serper"]["units"] == 2
    assert any(k.startswith("news:") for k in repo.list_sources(run_id))


def test_web_tool_returns_sources(tools, repo):
    mcp, run_id, http = tools
    out = mcp.fetch_target_client_info("Acme")
    item = out["company_overview"]
    assert item["source_id"].startswith("web_company_overview:")
    # identical snippet text across topics is one source per kind
    assert len(http.calls) == 7


def test_news_tool_without_key_reports_error(monkeypatch, tools, repo):
    mcp, run_id, _ = tools
    monkeypatch.setattr(
        mcp, "_search_client", lambda: SerperClient(api_key="", http=FakeHttp(), repo=repo)
    )
    out = mcp.fetch_target_client_latest_news("Nobody")
    assert "error" in out and "SERPER_API_KEY" in out["error"]


def test_network_is_blocked_in_tests():
    import socket

    with pytest.raises(RuntimeError, match="blocked"):
        socket.create_connection(("192.0.2.1", 80), timeout=1)


def test_results_carry_the_time_they_were_fetched(repo):
    from edge.search import FETCHED_AT

    http = FakeHttp()
    c = SerperClient(api_key="k", http=http, repo=repo, run_id=None)
    first = c.search("acme", kind="news")
    assert first[FETCHED_AT][:4].isdigit()
    assert c.search("acme", kind="news")[FETCHED_AT] == first[FETCHED_AT]


def test_old_cache_entries_get_the_time_they_were_stored(repo):
    from edge.search import FETCHED_AT, cache_key

    key = cache_key("serper", {"kind": "news", "q": "old", "num": 5})
    repo.cache_put(key, "serper", {}, {"news": []})
    got = SerperClient(api_key="k", http=FakeHttp(), repo=repo).search("old", kind="news")
    assert got[FETCHED_AT][:4].isdigit()


def test_news_text_states_a_calendar_date(tools, repo, monkeypatch):
    import edge.search

    mcp, run_id, http = tools
    monkeypatch.setattr(edge.search, "_now_iso", lambda: "2026-12-20T10:00:00+00:00")
    out = mcp.fetch_target_client_latest_news("Acme")
    content = out["execution_signals"][0]["content"]
    assert "published 2026-12-19" in content and "1 day ago" not in content


# ── the Researcher's page reader (decision 0014; endpoint unverified, BLOCKERS B18) ──


class ScrapeHttp:
    def __init__(self, body):
        self.body, self.calls = body, []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        return FakeResponse(self.body)


def test_page_reader_charges_reported_credits_caches_and_cuts_text(repo):
    from edge.search import MAX_PAGE_CHARS, SCRAPE_ENDPOINT, SerperPageReader

    run_id = repo.create_run("Acme")
    # The response shape seen in the live read of 2026-12-26 (B18).
    body = {
        "text": "x" * (MAX_PAGE_CHARS + 50),
        "markdown": "# x",
        "metadata": {"og:title": "t", "article:published_time": "2026-11-02T09:00:00Z"},
        "jsonld": {"@type": "Article", "dateModified": "2026-12-20T00:00:00Z"},
        "credits": 3,
    }
    http = ScrapeHttp(body)
    reader = SerperPageReader(api_key="k", http=http, repo=repo, run_id=run_id)
    page = reader.read("https://a.example/p")
    again = reader.read("https://a.example/p")
    assert len(http.calls) == 1 and http.calls[0][0] == SCRAPE_ENDPOINT
    assert http.calls[0][1]["json"] == {"url": "https://a.example/p", "includeMarkdown": True}
    assert len(page["text"]) == MAX_PAGE_CHARS and again["text"] == page["text"]
    assert (page["published"], page["published_from"]) == ("2026-11-02", "page metadata")
    usage = repo.usage_summary(run_id)["serper"]
    assert usage["units"] == 3 and usage["cache_hits"] == 1


def test_page_reader_charges_the_assumed_cost_when_none_is_reported(repo):
    from edge.search import SCRAPE_CREDITS_ASSUMED, SerperPageReader, credits_left

    run_id = repo.create_run("Acme")
    reader = SerperPageReader(api_key="k", http=ScrapeHttp({"text": "t"}), repo=repo, run_id=run_id)
    reader.read("https://a.example/q")
    assert repo.usage_summary(run_id)["serper"]["units"] == SCRAPE_CREDITS_ASSUMED
    assert credits_left(repo) == 2500 - SCRAPE_CREDITS_ASSUMED


def test_page_reader_needs_a_key(repo):
    from edge.search import SerperPageReader

    reader = SerperPageReader(api_key="", http=ScrapeHttp({}), repo=repo, run_id="r")
    with pytest.raises(SearchConfigError):
        reader.read("https://a.example/q")


def test_publish_date_from_jsonld_as_wikipedia_sends_it():
    from edge.search import published_date

    # Shape from the live read (B18): a dict, datePublished and dateModified side by side.
    body = {
        "metadata": {"og:title": "Burger King", "title": "Burger King"},
        "jsonld": {
            "@type": "Article",
            "datePublished": "2003-01-04T20:22:57Z",
            "dateModified": "2026-12-17T09:02:42Z",
        },
    }
    assert published_date(body) == ("2003-01-04", "structured data")


# ── news publisher and direct address (owner, 2026-12-27) ──
GOOGLE_REDIRECT = "https://www.google.com/url?q=CAESlgEBxCJF16KUH4S&sa=U&ved=x&usg=y"


def test_save_links_keeps_the_publisher_serper_sends(repo):
    from edge.search import collected_links, save_links

    run_id = repo.create_run("Acme")
    save_links(run_id, "news", [
        {"link": GOOGLE_REDIRECT, "title": "Acme opens 40 stores", "source": "Restaurant Dive"},
        {"link": "https://wire.example/b", "title": "No publisher given"},
    ], None, repo)  # fmt: skip
    links = {x["url"]: x for x in collected_links(repo, run_id)}
    assert links[GOOGLE_REDIRECT]["publisher"] == "Restaurant Dive"
    assert links["https://wire.example/b"]["publisher"] is None  # none sent: none guessed


@pytest.mark.parametrize(
    ("url", "direct"),
    [
        (GOOGLE_REDIRECT, None),  # an encoded token, never decoded or followed
        ("https://news.google.com/url?q=x", None),
        (
            "https://www.restaurantdive.com/news/acme/1/",
            "https://www.restaurantdive.com/news/acme/1/",
        ),
        ("https://www.google.com/about/", "https://www.google.com/about/"),  # not a redirect
        ("ftp://x.example/a", None),
        ("", None),
        (None, None),
    ],
)
def test_direct_url_is_the_link_only_when_it_is_not_a_google_redirect(url, direct):
    from edge.search import direct_url

    assert direct_url(url) == direct


def test_public_sources_return_publisher_and_direct_url_beside_the_link(repo):
    from edge.public_view import source_links
    from edge.search import save_links

    run_id = repo.create_run("Acme")
    repo.add_source(
        run_id, "news:0", "news", "Acme opens 40 stores | Acme grows. | Restaurant Dive"
    )
    save_links(run_id, "news", [{"link": GOOGLE_REDIRECT, "title": "Acme opens 40 stores",
                                 "source": "Restaurant Dive"}], None, repo)  # fmt: skip
    [row] = source_links(repo, run_id, {})
    assert row["links"] == [{"url": GOOGLE_REDIRECT, "title": "Acme opens 40 stores",
                             "publisher": "Restaurant Dive", "direct_url": None}]  # fmt: skip
