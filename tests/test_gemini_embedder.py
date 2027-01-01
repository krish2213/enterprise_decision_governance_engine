"""Gemini embedding provider: batched, cached, counted per run, retried. No network."""

import pytest

from edge.embeddings import EMBED_NODE, EMBED_PROVIDER, GeminiEmbedder, GeminiHttpError, use_run


class FakeApi:
    """Stands in for the Gemini embed call: one vector per text, records each request."""

    def __init__(self, fail_first=None):
        self.requests = []
        self.fail_first = list(fail_first or [])

    def __call__(self, texts, task_type):
        self.requests.append((list(texts), task_type))
        if self.fail_first:
            raise self.fail_first.pop(0)
        return [[float(len(t)), 1.0] for t in texts]


def _embedder(repo, api, **kw):
    return GeminiEmbedder("gemini-embedding-001", api, repo=repo, sleep=lambda s: None, **kw)


def test_documents_are_embedded_in_batches(repo):
    api = FakeApi()
    vecs = _embedder(repo, api, batch_size=2).embed_documents(["a", "bb", "ccc"])
    assert vecs == [[1.0, 1.0], [2.0, 1.0], [3.0, 1.0]]
    assert [r[0] for r in api.requests] == [["a", "bb"], ["ccc"]]
    assert {r[1] for r in api.requests} == {"RETRIEVAL_DOCUMENT"}


def test_query_uses_the_query_task():
    api = FakeApi()
    GeminiEmbedder("gemini-embedding-001", api, repo=None).embed_query("q")
    assert api.requests == [(["q"], "RETRIEVAL_QUERY")]


def test_cached_texts_are_not_sent_again(repo):
    api = FakeApi()
    e = _embedder(repo, api)
    e.embed_documents(["same", "other"])
    assert e.embed_documents(["same", "new"]) == [[4.0, 1.0], [3.0, 1.0]]
    assert [r[0] for r in api.requests] == [["same", "other"], ["new"]]


def test_requests_are_counted_for_the_run(repo):
    run_id = repo.create_run("Acme")
    e = _embedder(repo, FakeApi(), batch_size=2)
    with use_run(run_id):
        e.embed_documents(["a", "b", "c"])
        e.embed_documents(["a"])  # cache hit
    usage = repo.usage_summary(run_id)[EMBED_PROVIDER]
    assert usage["calls"] == 2
    assert usage["by_node"] == {EMBED_NODE: 2}
    assert usage["cache_hits"] == 1


def test_retryable_errors_back_off_then_succeed(repo):
    api = FakeApi(fail_first=[GeminiHttpError(503, {})])
    assert _embedder(repo, api).embed_query("x") == [1.0, 1.0]
    assert len(api.requests) == 2


def test_other_errors_are_raised(repo):
    api = FakeApi(fail_first=[ValueError("400 invalid argument")])
    with pytest.raises(ValueError):
        _embedder(repo, api).embed_query("x")


def test_wrong_vector_count_is_an_error(repo):
    with pytest.raises(RuntimeError, match="vectors"):
        _embedder(repo, lambda texts, task: []).embed_query("x")


def test_model_name_is_required(monkeypatch):
    import config

    monkeypatch.delenv("GEMINI_EMBED_MODEL", raising=False)
    with pytest.raises(config.ConfigError, match="GEMINI_EMBED_MODEL"):
        config.gemini_embed_model()
    monkeypatch.setenv("GEMINI_EMBED_MODEL", "text-thing")
    with pytest.raises(config.ConfigError):
        config.gemini_embed_model()
    monkeypatch.setenv("GEMINI_EMBED_MODEL", "models/gemini-embedding-001")
    assert config.gemini_embed_model() == "gemini-embedding-001"


def test_default_embedder_is_gemini_and_builds_offline(monkeypatch):
    from edge import embeddings

    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.setenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
    embeddings.set_embedder(None)
    try:
        e = embeddings.get_embedder()
        assert isinstance(e, GeminiEmbedder) and e.model == "gemini-embedding-001"
    finally:
        embeddings.set_embedder(None)


# ── The HTTP call (no SDK, so the tool server does not load google-genai) ──────


class FakeResponse:
    def __init__(self, status, payload):
        self.status_code, self._payload = status, payload

    def json(self):
        return self._payload


class FakePost:
    """Records the request; answers with a fixed response."""

    def __init__(self, response):
        self.response, self.calls = response, []

    def __call__(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return self.response


def _sdk_request(monkeypatch, model, texts, task):
    """What google-genai itself sends for the same call (httpx intercepted, offline)."""
    import json as jsonlib

    import httpx
    from google import genai
    from google.genai import types

    seen = {}

    def fake_request(self, *args, **kw):
        seen.update(url=str(kw["url"]), body=jsonlib.loads(kw["content"]), headers=kw["headers"])
        payload = {"embeddings": [{"values": [0.0]} for _ in texts]}
        return httpx.Response(200, json=payload, request=httpx.Request("POST", kw["url"]))

    monkeypatch.setattr(httpx.Client, "request", fake_request)
    client = genai.Client(api_key="FAKE-KEY")
    client.models.embed_content(
        model=model,
        contents=texts,
        config=types.EmbedContentConfig(task_type=task, output_dimensionality=768),
    )
    return seen


def test_request_matches_what_google_genai_sends(monkeypatch):
    from edge.embeddings import gemini_embed_fn

    texts = ["alpha", "beta"]
    sdk = _sdk_request(monkeypatch, "gemini-embedding-001", texts, "RETRIEVAL_DOCUMENT")
    post = FakePost(FakeResponse(200, {"embeddings": [{"values": [0.5]}, {"values": [1.0]}]}))
    embed = gemini_embed_fn("gemini-embedding-001", "FAKE-KEY", post=post)

    assert embed(texts, "RETRIEVAL_DOCUMENT") == [[0.5], [1.0]]
    sent = post.calls[0]
    assert sent["url"] == sdk["url"]
    assert sent["json"] == sdk["body"]
    assert sent["headers"]["x-goog-api-key"] == sdk["headers"]["x-goog-api-key"] == "FAKE-KEY"
    assert "FAKE-KEY" not in sent["url"]  # the key travels in a header, never in the URL
    assert sent["timeout"]


@pytest.mark.parametrize(
    "status, retry", [(429, True), (500, True), (503, True), (400, False), (403, False)]
)
def test_http_errors_are_raised_and_classified_for_retry(status, retry):
    from edge.embeddings import gemini_embed_fn
    from edge.failures import ai_problem

    body = {"error": {"code": status, "message": "quota or request problem"}}
    embed = gemini_embed_fn(
        "gemini-embedding-001", "SECRET-KEY", post=FakePost(FakeResponse(status, body))
    )
    with pytest.raises(RuntimeError) as info:
        embed(["x"], "RETRIEVAL_QUERY")
    assert str(status) in str(info.value)
    assert "SECRET-KEY" not in str(info.value)
    assert (ai_problem(info.value).kind == "busy") is retry


def test_tool_server_does_not_load_google_genai_or_numpy():
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    code = (
        "import sys, mcp_server; mcp_server.preload_native_modules(); "
        "print(sorted(m for m in ('google.genai', 'numpy') if m in sys.modules))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=120
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip() == "[]"
