"""Gemini embedding provider: batched, cached, counted per run, retried. No network."""

import pytest

from edge.embeddings import EMBED_NODE, EMBED_PROVIDER, GeminiEmbedder, use_run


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
    api = FakeApi(fail_first=[RuntimeError("503 Service Unavailable")])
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
