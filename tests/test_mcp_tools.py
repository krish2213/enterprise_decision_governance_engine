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


def _stored_run(repo, monkeypatch, *, sources=True, company=COMPANY, client=CLIENT):
    run_id = repo.create_run("Acme")
    monkeypatch.setenv("EDGE_RUN_ID", run_id)
    if sources:
        for sid, text in SOURCES.items():
            repo.add_source(run_id, sid, "test", text)
    if company is not None:
        repo.save_artifact(run_id, "company_context", company)
    if client is not None:
        repo.save_artifact(run_id, "client_context", client)
    return run_id


def test_scoring_tool_reads_stored_contexts_and_verifies_sources(mcp, repo, monkeypatch):
    run_id = _stored_run(repo, monkeypatch)
    r = mcp.calculate_relevance_score(run_id)
    assert r["status"] == "scored" and r["evidence"]["verified"] == 10


def test_scoring_tool_with_no_sources_is_insufficient(mcp, repo, monkeypatch):
    run_id = _stored_run(repo, monkeypatch, sources=False)
    r = mcp.calculate_relevance_score(run_id)
    assert r["status"] == "insufficient_evidence"
    assert r["evidence"]["failure_rate"] == 1.0


def test_scoring_tool_ignores_run_id_and_dicts_from_the_agent(mcp, repo, monkeypatch):
    run_id = _stored_run(repo, monkeypatch)
    expected = mcp.calculate_relevance_score(run_id)
    other = repo.create_run("Other")  # a different (empty) run the agent might name
    assert mcp.calculate_relevance_score(other) == expected
    assert mcp.calculate_relevance_score() == expected


def test_scoring_tool_drops_context_dicts_sent_over_mcp(mcp, repo, monkeypatch):
    import asyncio
    import json

    run_id = _stored_run(repo, monkeypatch)
    expected = mcp.calculate_relevance_score(run_id)
    bogus = {"profile": {"risk_level": "high"}, "claims": [{"dimension": "x"}], "score": 0.99}
    content = asyncio.run(
        mcp.mcp.call_tool(
            "calculate_relevance_score",
            {"run_id": run_id, "company_context_json": bogus, "client_context_json": bogus},
        )
    )
    blocks = content[0] if isinstance(content, tuple) else content
    assert json.loads(blocks[0].text) == expected


@pytest.mark.parametrize("missing", ["company_context", "client_context"])
def test_scoring_tool_missing_context_is_a_clear_failed_state(mcp, repo, monkeypatch, missing):
    kw = {"company" if missing == "company_context" else "client": None}
    run_id = _stored_run(repo, monkeypatch, **kw)
    r = mcp.calculate_relevance_score(run_id)
    assert r["status"] == "failed" and r["score"] is None
    assert r["decision_note"] == f"Scoring failed: missing or empty for this run: {missing}."


def test_scoring_tool_without_run_is_failed(mcp, monkeypatch):
    monkeypatch.delenv("EDGE_RUN_ID", raising=False)
    r = mcp.calculate_relevance_score("anything")
    assert r["status"] == "failed" and "no run" in r["decision_note"]


def test_news_tool_reports_explicit_error(mcp, monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "")
    out = mcp.fetch_target_client_latest_news("Acme")
    assert "error" in out


def test_tool_prints_go_to_stderr_not_stdout(capsys):
    import mcp_server

    @mcp_server.stdout_to_stderr
    def noisy(x):
        print("debug output from a library")
        return x * 2

    assert noisy(21) == 42
    out, err = capsys.readouterr()
    assert out == "" and "debug output from a library" in err


def test_every_registered_tool_sends_prints_to_stderr():
    import mcp_server

    tools = mcp_server.mcp._tool_manager.list_tools()
    assert len(tools) >= 5
    for t in tools:
        assert getattr(t.fn, "_stdout_to_stderr", False), t.name


def test_json_logs_go_to_stderr():
    import logging
    import sys

    from edge.logging_setup import configure_logging

    configure_logging()
    handlers = [h for h in logging.getLogger().handlers if getattr(h, "_edge_json", False)]
    assert handlers and all(h.stream is sys.stderr for h in handlers)
