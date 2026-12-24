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
