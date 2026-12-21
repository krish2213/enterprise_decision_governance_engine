"""Retrieval over document chunks stored in the run database (decision 0007).

The principal's documents are shared (it is the user's own company). Client documents
are per run: the run is given explicitly or by EDGE_RUN_ID (the tool server's run).
With no run, nothing is returned (never another run's documents)."""

import math
import os

from rag.doc_loader import PRINCIPAL_SCOPE


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _search(scope: str, query: str, k: int, embeddings=None, repo=None) -> list[str]:
    """Top-k chunk texts by cosine similarity. Plain Python: a run has a few hundred
    chunks at most, so no vector library is needed."""
    if repo is None:
        from edge.repository import get_repository

        repo = get_repository()
    chunks = repo.list_chunks(scope)
    if not chunks:
        return []
    if embeddings is None:
        from edge.embeddings import get_embedder

        embeddings = get_embedder()
    q = embeddings.embed_query(query)
    ranked = sorted(chunks, key=lambda c: _cosine(c["embedding"], q), reverse=True)
    return [c["text"] for c in ranked[:k]]


def retrieve_context(query: str, k: int = 5, embeddings=None, repo=None) -> list[str]:
    return _search(PRINCIPAL_SCOPE, query, k, embeddings, repo)


def retrieve_client_context(
    query: str, k: int = 5, run_id: str | None = None, embeddings=None, repo=None
) -> list[str]:
    run_id = run_id or os.getenv("EDGE_RUN_ID")
    if not run_id:
        return []
    return _search(run_id, query, k, embeddings, repo)
