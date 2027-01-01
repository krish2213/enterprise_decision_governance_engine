"""Embedding provider behind a small interface, so tests can inject a fake.

The default is Gemini's embedding API (decision 0007): no local model, so the backend
fits Render's 512 MB. Requests are batched, every vector is cached in the database by
a hash of model, task and text, and each request is counted per run under provider
`gemini_embed`, node `embedding`. The client is built lazily on first use.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from typing import Callable, Protocol

from edge import stop
from edge.calls import WAITS, run_tries
from edge.llm_budget import EMBED_PROVIDER, quota_window

EMBED_NODE = "embedding"
EMBED_DIM = 768  # smaller vectors than the model's default; plenty for similarity
BATCH_SIZE = 100


class Embedder(Protocol):
    def embed_query(self, text: str) -> list[float]: ...
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...


@contextlib.contextmanager
def use_run(run_id: str | None):
    """Count embedding requests made inside this block against run_id."""
    from error_handler import current_run_id as run_var

    token = run_var.set(run_id)
    try:
        yield
    finally:
        run_var.reset(token)


def current_run_id() -> str | None:
    """The pipeline's run (error_handler.current_run_id, set by main and use_run), else
    EDGE_RUN_ID (the tool server's run)."""
    from error_handler import current_run_id as run_var

    return run_var.get() or os.getenv("EDGE_RUN_ID") or None


def _cache_key(model: str, task: str, text: str) -> str:
    raw = json.dumps([EMBED_PROVIDER, model, EMBED_DIM, task, text], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class GeminiEmbedder:
    """embed_fn(texts, task_type) -> one vector per text (the API call, injectable)."""

    def __init__(
        self,
        model: str,
        embed_fn: Callable[[list[str], str], list[list[float]]],
        repo=None,
        batch_size: int = BATCH_SIZE,
        waits: tuple = WAITS,
        sleep=None,
    ):
        self.model, self._embed_fn, self.repo = model, embed_fn, repo
        self.batch_size, self.waits = batch_size, waits
        self._sleep = sleep or (lambda seconds: stop.wait(repo, current_run_id(), seconds))

    def embed_query(self, text: str) -> list[float]:
        return self._embed([str(text)], "RETRIEVAL_QUERY")[0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([str(t) for t in texts], "RETRIEVAL_DOCUMENT")

    def _embed(self, texts: list[str], task: str) -> list[list[float]]:
        keys = [_cache_key(self.model, task, t) for t in texts]
        out: list[list[float] | None] = [None] * len(texts)
        if self.repo is not None:
            for i, k in enumerate(keys):
                out[i] = self.repo.cache_get(k)
            if any(v is not None for v in out):
                self.repo.record_usage(
                    current_run_id(),
                    EMBED_PROVIDER,
                    EMBED_NODE,
                    "embed",
                    0,
                    True,
                    model=self.model,
                    status="cached",
                )
        missing = [i for i, v in enumerate(out) if v is None]
        for start in range(0, len(missing), self.batch_size):
            batch = missing[start : start + self.batch_size]
            vectors = self._request([texts[i] for i in batch], task)
            for i, vec in zip(batch, vectors, strict=True):
                out[i] = vec
                if self.repo is not None:
                    self.repo.cache_put(
                        keys[i], EMBED_PROVIDER, {"model": self.model, "task": task}, vec
                    )
        return out  # type: ignore[return-value]

    def _request(self, texts: list[str], task: str) -> list[list[float]]:
        run_id = current_run_id()
        vectors = run_tries(
            lambda: self._embed_fn(texts, task),
            repo=self.repo,
            run_id=run_id,
            provider=EMBED_PROVIDER,
            node=EMBED_NODE,
            kind="embed",
            model=self.model,
            sleep=self._sleep,
            before=lambda: stop.check(self.repo, run_id),
            reset_at=lambda: quota_window(datetime.now(timezone.utc))[1],
            waits=self.waits,
        )
        if len(vectors) != len(texts):
            raise IncompleteEmbedding(
                f"Embedding API returned {len(vectors)} vectors for {len(texts)} texts."
            )
        return [list(map(float, v)) for v in vectors]


class IncompleteEmbedding(RuntimeError):
    """The embedding API answered with fewer vectors than texts."""

    fail_key = "ai_unreadable"


class GeminiHttpError(RuntimeError):
    """An error answer from the embedding API, in the shape of google.genai's APIError:
    `code` and `details` (the JSON body), read by edge.failures.ai_problem."""

    def __init__(self, code: int, details: dict):
        error = details.get("error") if isinstance(details.get("error"), dict) else {}
        message = str(error.get("message") or "")[:300]
        super().__init__(f"Gemini embedding API HTTP {code}: {message}")
        self.code, self.details = code, details


API_BASE = "https://generativelanguage.googleapis.com/v1beta"
REQUEST_TIMEOUT_S = 60


def gemini_embed_fn(
    model: str, api_key: str, post: Callable | None = None
) -> Callable[[list[str], str], list[list[float]]]:
    """One batchEmbedContents request per call, over plain HTTPS.

    The google-genai SDK is not used here: it costs the tool server about 34 MB, and
    the tool server needs only this call. The request is the one google-genai sends
    (a test compares them). The key goes in a header, never in the URL or in errors.
    """
    if post is None:
        import requests

        post = requests.post
    name = f"models/{model}"
    url = f"{API_BASE}/{name}:batchEmbedContents"

    def embed(texts: list[str], task: str) -> list[list[float]]:
        body = {
            "requests": [
                {
                    "content": {"parts": [{"text": t}], "role": "user"},
                    "taskType": task,
                    "outputDimensionality": EMBED_DIM,
                    "model": name,
                }
                for t in texts
            ]
        }
        headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
        resp = post(url, headers=headers, json=body, timeout=REQUEST_TIMEOUT_S)
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if resp.status_code != 200:
            raise GeminiHttpError(resp.status_code, data if isinstance(data, dict) else {})
        return [e.get("values") or [] for e in (data.get("embeddings") or [])]

    return embed


_lock = threading.Lock()
_embedder: Embedder | None = None


def get_embedder() -> Embedder:
    global _embedder
    with _lock:
        if _embedder is None:
            import config
            from edge.repository import get_repository

            model = config.gemini_embed_model()
            _embedder = GeminiEmbedder(
                model, gemini_embed_fn(model, config.gemini_api_key()), repo=get_repository()
            )
        return _embedder


def set_embedder(embedder: Embedder | None) -> None:
    """Override the provider (tests) or reset it (None)."""
    global _embedder
    with _lock:
        _embedder = embedder
