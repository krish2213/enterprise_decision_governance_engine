"""MCP tool functions called directly (no MCP transport, no network)."""

import pytest

from tests.fakes import KeywordEmbeddings
from tests.test_score_contexts import CLIENT, COMPANY, SOURCES


@pytest.fixture
def mcp(monkeypatch, repo):
    import mcp_server
    from edge.embeddings import set_embedder

    monkeypatch.setattr(mcp_server, "get_repository", lambda: repo)
    import edge.repository

    monkeypatch.setattr(edge.repository, "get_repository", lambda url=None: repo)
    set_embedder(KeywordEmbeddings())
    yield mcp_server
    set_embedder(None)


def test_principal_tool_registers_sources_for_run(mcp, repo, monkeypatch):
    run_id = repo.create_run("Acme")
    monkeypatch.setenv("EDGE_RUN_ID", run_id)
    monkeypatch.setattr(mcp, "retrieve_context", lambda q: ["chunk one\nline", "chunk one\nline"])
    out = mcp.retrieve_principal_company_context()
    assert len(out["sources"]) == 1
    sid = out["sources"][0]["source_id"]
    assert sid.startswith("principal_doc:")
    assert repo.list_sources(run_id) == {sid: "chunk one line"}


def test_client_docs_tool_without_store_returns_no_sources(mcp, monkeypatch):
    monkeypatch.delenv("EDGE_CLIENT_VECTOR_DIR", raising=False)
    assert mcp.retrieve_target_client_internal_docs() == {"sources": []}


def test_scoring_tool_verifies_against_stored_sources(mcp, repo, monkeypatch):
    run_id = repo.create_run("Acme")
    monkeypatch.setenv("EDGE_RUN_ID", run_id)
    for sid, text in SOURCES.items():
        repo.add_source(run_id, sid, "test", text)
    r = mcp.calculate_relevance_score(COMPANY, CLIENT)
    assert r["status"] == "scored" and r["evidence"]["verified"] == 10


def test_scoring_tool_with_no_sources_is_insufficient(mcp, repo, monkeypatch):
    monkeypatch.setenv("EDGE_RUN_ID", repo.create_run("Acme"))
    r = mcp.calculate_relevance_score(COMPANY, CLIENT)
    assert r["status"] == "insufficient_evidence"
    assert r["evidence"]["failure_rate"] == 1.0


def test_news_tool_reports_explicit_error(mcp, monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "")
    out = mcp.fetch_target_client_latest_news("Acme")
    assert "error" in out
